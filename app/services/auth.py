"""Login, logout and turning a session cookie back into a user (ADR 0004)."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidCredentials
from app.core.security import PasswordHasher, hash_token, new_token
from app.models import User, UserSession
from app.models.user_session import USER_AGENT_MAX_LENGTH
from app.repositories import SessionRepository, UserRepository
from app.schemas.auth import CurrentSession, LoginResult

logger = logging.getLogger(__name__)

# last_seen_at is saved at most this often per session. The idle timeout is minutes
# long, so a minute of imprecision is harmless, and most page views then cost no write.
LAST_SEEN_UPDATE_INTERVAL = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class ClientInfo:
    """Where a login came from, stored on the session for the user's own security view."""

    ip_address: IPv4Address | IPv6Address | None
    user_agent: str | None


class AuthService:
    """Use cases for signing in and out. Each public method commits at most once."""

    def __init__(self, db: AsyncSession, hasher: PasswordHasher, settings: Settings) -> None:
        self.db = db
        self.hasher = hasher
        self.settings = settings
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)

    async def login(self, email: str, password: str, client: ClientInfo) -> LoginResult:
        """Check the email and password, then start a new session.

        Raises InvalidCredentials, with the same message whatever went wrong.
        """
        user = await self.users.get_by_email(email.strip())
        # Always run the slow password check, even with no user or no password, so
        # every failure takes the same time (see PasswordHasher.verify).
        checked_hash = user.password_hash if user else None
        check = await self.hasher.verify(password, checked_hash)

        if user is not None and check.valid:
            # The check takes a while, and the password may have been reset meanwhile. That
            # reset ended every session, so the old password must not start a new one now.
            # Lock the user, so that nothing changes from here on, and look again.
            user = await self.users.lock(user.id)
            if user is not None and user.password_hash != checked_hash:
                check = await self.hasher.verify(password, user.password_hash)

        failure = self._failure_reason(user, check.valid)
        # `or user is None` adds nothing at run time (that case has a reason already);
        # it lets Pyright know that `user` is a User, not None, after this block.
        if failure is not None or user is None:
            # Only an id and a reason: never the email or the password (PII in logs).
            logger.info(
                "login failed",
                extra={"reason": failure, "user_id": user.id if user else None},
            )
            raise InvalidCredentials()

        if check.new_hash is not None:
            # The stored hash used older settings: replace it while we know the password.
            user.password_hash = check.new_hash

        now = datetime.now(UTC)
        # A brand-new random token on every login. A token that existed before login
        # (planted by an attacker, say) can never become a signed-in session.
        token = new_token()
        session = UserSession(
            user=user,
            token_hash=hash_token(token),
            csrf_token=new_token(),
            ip_address=client.ip_address,
            user_agent=client.user_agent[:USER_AGENT_MAX_LENGTH] if client.user_agent else None,
            expires_at=now + self.settings.session_lifetime,
            last_seen_at=now,
        )
        self.sessions.add(session)
        user.last_login_at = now
        await self.db.commit()

        logger.info("login succeeded", extra={"user_id": user.id})
        return LoginResult(session_token=token, session=self._current(session, user))

    async def resolve(self, token: str) -> CurrentSession | None:
        """Return who is signed in with this cookie value, or None if nobody is.

        None covers every bad case: unknown token, past the absolute lifetime, idle too
        long, or the user was deactivated. An ended session is deleted on the spot.
        """
        session = await self.sessions.get_with_user(hash_token(token))
        if session is None:
            return None

        now = datetime.now(UTC)
        ended = (
            now >= session.expires_at
            or now - session.last_seen_at >= self.settings.session_idle_timeout
            or not session.user.is_active
        )
        if ended:
            await self.db.delete(session)
            await self.db.commit()
            return None

        if now - session.last_seen_at >= LAST_SEEN_UPDATE_INTERVAL:
            session.last_seen_at = now
            await self.db.commit()

        return self._current(session, session.user)

    async def logout(self, token: str) -> None:
        """End the session for this cookie value. Doing it twice is harmless."""
        if await self.sessions.delete_by_token_hash(hash_token(token)):
            await self.db.commit()
            logger.info("logout")

    @staticmethod
    def _failure_reason(user: User | None, password_valid: bool) -> str | None:
        """Why a login must fail, for the log only. None means it may succeed."""
        if user is None:
            return "unknown_email"
        if user.password_hash is None:
            return "no_password_set"
        if not password_valid:
            return "wrong_password"
        if not user.is_active:
            return "inactive"
        return None

    @staticmethod
    def _current(session: UserSession, user: User) -> CurrentSession:
        return CurrentSession(
            user_id=user.id, role=user.role, full_name=user.full_name, csrf_token=session.csrf_token
        )
