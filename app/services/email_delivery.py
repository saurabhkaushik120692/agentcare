"""Sending the emails that wait in the outbox (ADR 0008)."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ExternalServiceError
from app.core.security import hash_token, new_token
from app.integrations.email import EmailSender, OutgoingEmail
from app.models import EmailKind, EmailOutbox, EmailStatus, TokenPurpose, User, UserToken
from app.repositories import EmailOutboxRepository, UserRepository, UserTokenRepository
from app.services.email_texts import (
    activation_email,
    already_registered_email,
    password_changed_email,
    password_reset_email,
)

logger = logging.getLogger(__name__)

# How long to wait after the first, second, third and fourth failure. The growing gaps
# get past a short glitch quickly and still survive an outage of a couple of hours.
RETRY_DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1

# While we send an email, no other worker may take it for this long. If this worker dies
# half way, the email becomes due again afterwards. It must be longer than the slowest
# send, which is a handful of SMTP steps of at most 10 seconds each.
CLAIM_DURATION = timedelta(minutes=5)

ACTIVATION_LINK_LIFETIME = timedelta(hours=72)
# Much shorter: this link opens an account that is in use, and whoever asked for it is
# waiting for the email.
RESET_LINK_LIFETIME = timedelta(hours=1)


class EmailDeliveryService:
    """Sends one waiting email at a time.

    Unlike most services, one call commits several times, on purpose. Each commit saves
    how far we got before the next risky thing, so a crash never loses an email.
    """

    def __init__(self, db: AsyncSession, sender: EmailSender, settings: Settings) -> None:
        self.db = db
        self.sender = sender
        self.settings = settings
        self.outbox = EmailOutboxRepository(db)
        self.users = UserRepository(db)
        self.tokens = UserTokenRepository(db)

    async def send_next(self) -> bool:
        """Handle the next due email. Return False if there was none.

        True means "one was handled", whether or not it could be sent, so the caller
        keeps calling until it gets False.

        If the worker dies after the mail server accepted the email but before we save
        that, the email is sent again later. The patient then has two working links,
        which is harmless. The other order (mark as sent, then send) could lose it.
        """
        row = await self._claim()
        if row is None:
            return False
        if row.status is EmailStatus.FAILED:
            return True

        # Kept outside `row`, whose values can't be read any more after a rollback.
        row_id = row.id
        try:
            email = await self._compose(row)
            if email is None:
                await self.db.delete(row)
                await self.db.commit()
                logger.info("email dropped, no longer needed", extra={"email_id": row_id})
                return True
            # Save the new token before sending, so the link works when it arrives. The
            # commit also gives the database connection back while the mail server is slow.
            await self.db.commit()
            await self.sender.send(email)
        except Exception as exc:
            # Every exception, not only ExternalServiceError: a bug in one email must not
            # stop the ones behind it. The failure is logged and the email retried.
            await self.db.rollback()
            await self._record_failure(row, exc)
            return True

        row.status = EmailStatus.SENT
        row.sent_at = datetime.now(UTC)
        row.last_error = None
        await self.db.commit()
        logger.info("email sent", extra={"email_id": row_id, "kind": row.kind})
        return True

    async def _claim(self) -> EmailOutbox | None:
        """Take the next due email and commit, so other workers leave it alone."""
        now = datetime.now(UTC)
        row = await self.outbox.lock_next_due(now)
        if row is None:
            return None
        if row.attempts >= MAX_ATTEMPTS:
            # Its last try never finished: the worker died in the middle of it. Without
            # this check, an email that crashes the worker would be retried for ever.
            row.status = EmailStatus.FAILED
            row.last_error = "Interrupted"
            logger.error("email failed for good", extra={"email_id": row.id})
        else:
            row.attempts += 1
            row.next_attempt_at = now + CLAIM_DURATION
        await self.db.commit()
        return row

    async def _compose(self, row: EmailOutbox) -> OutgoingEmail | None:
        """Write the email, or return None if it should no longer be sent."""
        # Locked until the new token is saved. If staff correct the email address at this
        # moment, they wait, and then cancel this link too, not only the older ones.
        user = await self.users.lock(row.user_id)
        if user is None or not user.is_active:
            return None

        match row.kind:
            case EmailKind.ACTIVATION:
                if user.password_hash is not None:
                    # Activated in the meantime. A new link would let whoever holds it
                    # change the password of an account that is in use.
                    return None
                return activation_email(
                    user.email,
                    self._link_with_token(
                        "/activate", user, TokenPurpose.ACTIVATION, ACTIVATION_LINK_LIFETIME
                    ),
                    valid_hours=int(ACTIVATION_LINK_LIFETIME.total_seconds() // 3600),
                )
            case EmailKind.ALREADY_REGISTERED:
                return already_registered_email(
                    user.email, self._link("/login"), self._link("/forgot-password")
                )
            case EmailKind.PASSWORD_RESET:
                if user.password_hash is None:
                    # Only an activation link may set the first password.
                    return None
                return password_reset_email(
                    user.email,
                    self._link_with_token(
                        "/reset-password", user, TokenPurpose.PASSWORD_RESET, RESET_LINK_LIFETIME
                    ),
                    valid_minutes=int(RESET_LINK_LIFETIME.total_seconds() // 60),
                )
            case EmailKind.PASSWORD_CHANGED:
                return password_changed_email(user.email, self._link("/forgot-password"))

    def _link_with_token(
        self, path: str, user: User, purpose: TokenPurpose, lifetime: timedelta
    ) -> str:
        """Create a token for `user`. The database gets its hash, only the email the token."""
        token = new_token()
        self.tokens.add(
            UserToken(
                user_id=user.id,
                purpose=purpose,
                token_hash=hash_token(token),
                expires_at=datetime.now(UTC) + lifetime,
            )
        )
        return self._link(f"{path}?token={token}")

    def _link(self, path: str) -> str:
        return str(self.settings.public_base_url).rstrip("/") + path

    async def _record_failure(self, row: EmailOutbox, exc: Exception) -> None:
        """Plan the next try, or give up after the last one."""
        # The rollback made `row` stale. Read it again: async code can't do that lazily.
        await self.db.refresh(row)
        # Only the error's type: a mail server's reply can contain the patient's address.
        row.last_error = type(exc.__cause__ or exc).__name__
        gave_up = row.attempts >= MAX_ATTEMPTS
        if gave_up:
            row.status = EmailStatus.FAILED
        else:
            row.next_attempt_at = datetime.now(UTC) + RETRY_DELAYS[row.attempts - 1]
        await self.db.commit()

        logger.log(
            logging.ERROR if gave_up else logging.WARNING,
            "email failed for good" if gave_up else "email failed, will retry",
            extra={"email_id": row.id, "attempts": row.attempts, "error": row.last_error},
            # A mail server being down is expected and needs no traceback. Anything else
            # is a bug, and the traceback shows where.
            exc_info=None if isinstance(exc, ExternalServiceError) else exc,
        )
