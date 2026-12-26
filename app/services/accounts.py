"""Rules about accounts that more than one service needs.

Activating an account (registration.py) and resetting a password (password_reset.py) use
the same password rules, the same emailed links and the same limit on emails.

These are plain functions, not a base class: a service calls the ones it needs, and each
says in its parameters exactly what it works with.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import WeakPassword
from app.core.security import hash_token
from app.models import EmailKind, EmailOutbox, TokenPurpose, User
from app.repositories import EmailOutboxRepository, UserRepository, UserTokenRepository

# At most one email of each kind per person in this time. Otherwise anyone could use our
# forms to fill a stranger's inbox. Counted per kind, so that asking for one kind again and
# again (which a stranger can do) never holds back another kind.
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


async def lock_user_for_link(db: AsyncSession, token: str, purpose: TokenPurpose) -> User | None:
    """The active user this emailed link belongs to, locked, or None if it can't be used.

    The caller must still check that the account is in the right state for this purpose.
    """
    tokens = UserTokenRepository(db)
    lookup = (hash_token(token), purpose, datetime.now(UTC))
    row = await tokens.get_valid(*lookup)
    if row is None:
        return None
    user = await UserRepository(db).lock(row.user_id)
    # Look again. We may have waited for the lock while another request used this link (a
    # double click) or cancelled it (staff corrected the email).
    if await tokens.get_valid(*lookup) is None:
        return None
    return user if user is not None and user.is_active else None


async def queue_email(db: AsyncSession, user: User, kind: EmailKind) -> bool:
    """Put an email in the outbox, unless this person was sent the same kind just now.

    Call it with the user row locked or new. Otherwise two requests at the same moment
    could both see "nothing sent lately".
    """
    outbox = EmailOutboxRepository(db)
    last = await outbox.last_created_at(user.id, kind)
    if last is not None and datetime.now(UTC) - last < EMAIL_COOLDOWN:
        return False
    outbox.add(EmailOutbox(user_id=user.id, kind=kind))
    return True
