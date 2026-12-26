"""Registering patients and activating their accounts.

Everyone ends up in the same place: an account without a password, and an emailed link
that lets the owner of the mailbox choose one. Nobody else can ever set it, so signing up
with someone else's email address gains nothing.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidLink, WeakPassword
from app.core.security import PasswordHasher, hash_token
from app.models import (
    AuditAction,
    EmailKind,
    EmailOutbox,
    PatientProfile,
    Role,
    TokenPurpose,
    User,
    UserToken,
)
from app.repositories import (
    EmailOutboxRepository,
    PatientProfileRepository,
    UserRepository,
    UserTokenRepository,
)
from app.schemas.registration import PatientDetails
from app.services import audit

logger = logging.getLogger(__name__)

# At most one email per person in this time. Otherwise anyone could use our form to fill
# a stranger's inbox.
EMAIL_COOLDOWN = timedelta(minutes=5)

# NIST SP 800-63B asks for at least 15 characters when a password is the only thing
# protecting an account, and advises against rules like "one capital and one symbol".
PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 1024


def check_new_password(password: str, user: User) -> None:
    """Raise WeakPassword, with a reason to show, if `user` may not use this password."""
    if len(password) < PASSWORD_MIN_LENGTH:
        raise WeakPassword(
            f"Use at least {PASSWORD_MIN_LENGTH} characters. A few unrelated words work well."
        )
    if len(password) > PASSWORD_MAX_LENGTH:
        raise WeakPassword(f"Use at most {PASSWORD_MAX_LENGTH} characters.")
    # casefold() is lower() for comparing: it also handles letters such as the German ß.
    if password.casefold() in {user.email.casefold(), user.full_name.casefold()}:
        raise WeakPassword("Don't use your name or email address as your password.")


class RegistrationService:
    def __init__(self, db: AsyncSession, ctx: RequestContext, hasher: PasswordHasher) -> None:
        self.db = db
        self.ctx = ctx
        self.hasher = hasher
        self.users = UserRepository(db)
        self.profiles = PatientProfileRepository(db)
        self.tokens = UserTokenRepository(db)
        self.outbox = EmailOutboxRepository(db)

    async def sign_up(self, details: PatientDetails) -> None:
        """A patient registers themselves.

        Returns nothing on purpose. The page must say "check your email" whatever
        happened, or it would tell a stranger which emails have accounts. What really
        happened is only in the log and in the email.
        """
        try:
            await self._sign_up(details)
        except IntegrityError:
            # Two sign-ups with the same new email at the same moment: both found no
            # user, both inserted one, and the unique index refused the second. Start
            # over; this time the user is found.
            await self.db.rollback()
            await self._sign_up(details)

    async def _sign_up(self, details: PatientDetails) -> None:
        user = await self.users.lock_by_email(details.email)
        if user is None:
            user = await self._create_patient(details)
            audit.record(self.db, self.ctx, AuditAction.PATIENT_SELF_REGISTERED, user)
            outcome = "created"
            await self._queue_email(user, EmailKind.ACTIVATION)
        elif not user.is_active:
            outcome = "inactive_account"
        elif user.password_hash is not None:
            outcome = "already_registered"
            await self._queue_email(user, EmailKind.ALREADY_REGISTERED)
        else:
            outcome = "not_activated_yet"
            await self._update_own_details(user, details)
            await self._queue_email(user, EmailKind.ACTIVATION)
        await self.db.commit()
        logger.info("patient sign-up", extra={"outcome": outcome, "user_id": user.id})

    async def is_activation_link_valid(self, token: str) -> bool:
        """Can this link still be used? For showing the page; it changes nothing.

        Opening a link must not use it up, because many mail systems open every link in
        an email to scan it.
        """
        return await self._usable_token(token) is not None

    async def activate(self, token: str, password: str) -> None:
        """Set the first password of the account this link belongs to.

        Raises InvalidLink, or WeakPassword (the link then still works).
        """
        row = await self._usable_token(token)
        if row is None:
            raise InvalidLink()
        user = row.user
        check_new_password(password, user)

        now = datetime.now(UTC)
        user.password_hash = await self.hasher.hash(password)
        # Only someone who can read this mailbox has the link.
        user.email_verified_at = now
        # Resending makes several links. Using one ends them all.
        await self.tokens.mark_all_used(user.id, TokenPurpose.ACTIVATION, now)
        audit.record(self.db, self.ctx, AuditAction.ACCOUNT_ACTIVATED, user)
        await self.db.commit()
        logger.info("account activated", extra={"user_id": user.id})

    async def _usable_token(self, token: str) -> UserToken | None:
        row = await self.tokens.lock_valid(
            hash_token(token), TokenPurpose.ACTIVATION, datetime.now(UTC)
        )
        # An activation link must never change the password of an account that has one.
        if row is None or not row.user.is_active or row.user.password_hash is not None:
            return None
        return row

    async def _create_patient(self, details: PatientDetails) -> User:
        """Add the user and their profile. The user has no password yet."""
        user = User(
            email=details.email,
            full_name=details.full_name,
            phone=details.phone,
            role=Role.PATIENT,
        )
        self.users.add(user)
        self.profiles.add(PatientProfile(user=user, date_of_birth=details.date_of_birth))
        await self.db.flush()  # INSERT now, so the user has an id
        return user

    async def _update_own_details(self, user: User, details: PatientDetails) -> None:
        """Signed up again before activating, perhaps to fix a typo: keep the new details.

        Not for a walk-in. Staff checked those details in person, and this form can be
        filled in by anyone who knows the email address.
        """
        profile = await self.profiles.get_by_user_id(user.id)
        if profile is None or profile.registered_by_user_id is not None:
            return
        user.full_name = details.full_name
        user.phone = details.phone
        profile.date_of_birth = details.date_of_birth
        audit.record(
            self.db, self.ctx, AuditAction.PATIENT_SELF_REGISTERED, user, {"repeated": True}
        )

    async def _queue_email(self, user: User, kind: EmailKind) -> bool:
        """Put an email in the outbox, unless this person was sent one just now.

        Call it with the user row locked or new. Otherwise two requests at the same
        moment could both see "nothing sent lately".
        """
        last = await self.outbox.last_created_at(user.id)
        if last is not None and datetime.now(UTC) - last < EMAIL_COOLDOWN:
            return False
        self.outbox.add(EmailOutbox(user_id=user.id, kind=kind))
        return True
