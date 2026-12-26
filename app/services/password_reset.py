"""Choosing a new password when the old one is forgotten.

Works like activation: whoever can read the account's mailbox gets a link, and the link
lets them choose a password.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidLink
from app.core.security import PasswordHasher
from app.models import AuditAction, EmailKind, EmailOutbox, TokenPurpose, User
from app.repositories import (
    EmailOutboxRepository,
    SessionRepository,
    UserRepository,
    UserTokenRepository,
)
from app.services import audit
from app.services.accounts import check_new_password, lock_user_for_link, queue_email

logger = logging.getLogger(__name__)


class PasswordResetService:
    def __init__(self, db: AsyncSession, ctx: RequestContext, hasher: PasswordHasher) -> None:
        self.db = db
        self.ctx = ctx
        self.hasher = hasher
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)
        self.tokens = UserTokenRepository(db)
        self.outbox = EmailOutboxRepository(db)

    async def request_reset(self, email: str) -> None:
        """Someone says they forgot the password of this account.

        Returns nothing on purpose, like sign_up(): the page must give the same answer
        whatever happened, or it would tell a stranger which emails have accounts.

        `email` must come from a checked form (the EmailAddress type).
        """
        user = await self.users.lock_by_email(email)
        if user is None:
            outcome = "unknown_email"
        elif not user.is_active:
            outcome = "inactive_account"
        elif user.password_hash is None:
            # Nothing to reset yet. What they need is the link to choose a first password.
            outcome = "not_activated_yet"
            await queue_email(self.db, user, EmailKind.ACTIVATION)
        else:
            outcome = "requested"
            await queue_email(self.db, user, EmailKind.PASSWORD_RESET)
        await self.db.commit()
        # No audit event: anyone can ask, for any email, as often as they like. Only a
        # reset that happened belongs in the trail.
        logger.info(
            "password reset requested",
            extra={"outcome": outcome, "user_id": user.id if user else None},
        )

    async def is_link_valid(self, token: str) -> bool:
        """Can this link still be used? For showing the page; it changes nothing."""
        return await self._user_for_link(token) is not None

    async def reset(self, token: str, password: str) -> None:
        """Set a new password and sign the user out everywhere.

        Raises InvalidLink, or WeakPassword (the link then still works).
        """
        user = await self._user_for_link(token)
        if user is None:
            raise InvalidLink()
        check_new_password(password, user)

        now = datetime.now(UTC)
        user.password_hash = await self.hasher.hash(password)
        if user.email_verified_at is None:
            # Only someone who can read this mailbox has the link.
            user.email_verified_at = now
        await self.tokens.mark_all_used(user.id, TokenPurpose.PASSWORD_RESET, now)
        # Whoever knew the old password may still be signed in somewhere.
        sessions_ended = await self.sessions.delete_all_for_user(user.id)
        # Straight into the outbox, not through queue_email(): the owner must hear about
        # every change, also about a second one within a few minutes.
        self.outbox.add(EmailOutbox(user_id=user.id, kind=EmailKind.PASSWORD_CHANGED))
        audit.record(self.db, self.ctx, AuditAction.PASSWORD_RESET, user)
        await self.db.commit()
        logger.info("password reset", extra={"user_id": user.id, "sessions_ended": sessions_ended})

    async def _user_for_link(self, token: str) -> User | None:
        """The user whose password this link may change, locked, or None."""
        user = await lock_user_for_link(self.db, token, TokenPurpose.PASSWORD_RESET)
        # Only an activation link may set the first password.
        return user if user is not None and user.password_hash is not None else None
