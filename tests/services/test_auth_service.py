"""Tests for AuthService against the real test database."""

import logging
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidCredentials
from app.core.security import PasswordHasher, hash_token
from app.models import Role, User, UserSession
from app.services.auth import AuthService, ClientInfo
from tests.support.factories import make_session, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

PASSWORD = "correct horse battery staple"
CLIENT = ClientInfo(ip_address=IPv4Address("203.0.113.7"), user_agent="Firefox/140.0")


@pytest.fixture
def hasher() -> PasswordHasher:
    return PasswordHasher(cheap_argon2())


@pytest.fixture
def auth(db_session: AsyncSession, hasher: PasswordHasher, db_settings: Settings) -> AuthService:
    return AuthService(db_session, hasher, db_settings)


async def add_user(
    db_session: AsyncSession,
    hasher: PasswordHasher,
    email: str = "ana@example.com",
    **overrides: object,
) -> User:
    """Save a user whose password is PASSWORD, unless the test overrides it."""
    fields: dict[str, object] = {"password_hash": await hasher.hash(PASSWORD), **overrides}
    user = make_user(email, **fields)
    db_session.add(user)
    await db_session.flush()
    return user


async def count_sessions(db_session: AsyncSession) -> int:
    return await db_session.scalar(select(func.count()).select_from(UserSession)) or 0


# --- login -------------------------------------------------------------------------


async def test_login_starts_a_session(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher, db_settings: Settings
) -> None:
    user = await add_user(db_session, hasher, full_name="Ana Patient", role=Role.PATIENT)
    before = datetime.now(UTC)

    result = await auth.login("ana@example.com", PASSWORD, CLIENT)

    assert result.session.user_id == user.id
    assert result.session.role == Role.PATIENT
    assert result.session.full_name == "Ana Patient"
    stored = await db_session.scalar(select(UserSession))
    assert stored is not None
    # The database holds the token's hash, never the token itself.
    assert stored.token_hash == hash_token(result.session_token)
    assert stored.csrf_token == result.session.csrf_token
    assert stored.ip_address == IPv4Address("203.0.113.7")
    assert stored.user_agent == "Firefox/140.0"
    expected_expiry = before + db_settings.session_lifetime
    assert expected_expiry <= stored.expires_at <= expected_expiry + timedelta(seconds=5)
    assert user.last_login_at is not None
    assert user.last_login_at >= before


async def test_login_ignores_email_case_and_surrounding_spaces(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    await add_user(db_session, hasher, email="ana@example.com")

    result = await auth.login("  Ana@Example.COM ", PASSWORD, CLIENT)

    assert result.session_token


async def test_each_login_gets_new_tokens(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    await add_user(db_session, hasher)

    first = await auth.login("ana@example.com", PASSWORD, CLIENT)
    second = await auth.login("ana@example.com", PASSWORD, CLIENT)

    assert first.session_token != second.session_token
    assert first.session.csrf_token != second.session.csrf_token
    # One session per browser: signing in again elsewhere keeps the first one.
    assert await count_sessions(db_session) == 2


@pytest.mark.parametrize(
    ("email", "password", "user_fields", "reason"),
    [
        ("bob@example.com", PASSWORD, {}, "unknown_email"),
        ("ana@example.com", "wrong password", {}, "wrong_password"),
        ("ana@example.com", PASSWORD, {"password_hash": None}, "no_password_set"),
        ("ana@example.com", PASSWORD, {"is_active": False}, "inactive"),
    ],
)
async def test_every_failed_login_looks_the_same(
    auth: AuthService,
    db_session: AsyncSession,
    hasher: PasswordHasher,
    caplog: pytest.LogCaptureFixture,
    email: str,
    password: str,
    user_fields: dict[str, object],
    reason: str,
) -> None:
    await add_user(db_session, hasher, "ana@example.com", **user_fields)
    caplog.set_level(logging.INFO, logger="app.services.auth")

    with pytest.raises(InvalidCredentials) as caught:
        await auth.login(email, password, CLIENT)

    # Same message for the user whatever the reason...
    assert caught.value.message == "Email or password is incorrect."
    assert await count_sessions(db_session) == 0
    # ...while the log records the real reason, and never the password.
    record = next(r for r in caplog.records if r.getMessage() == "login failed")
    assert record.__dict__["reason"] == reason
    assert password not in caplog.text


async def test_login_cuts_a_very_long_user_agent(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    await add_user(db_session, hasher)

    await auth.login("ana@example.com", PASSWORD, ClientInfo(None, "x" * 2000))

    stored = await db_session.scalar(select(UserSession))
    assert stored is not None
    assert stored.user_agent == "x" * 512


async def test_login_upgrades_a_hash_made_with_old_settings(
    db_session: AsyncSession, db_settings: Settings
) -> None:
    old_hash = await PasswordHasher(cheap_argon2(time_cost=1)).hash(PASSWORD)
    user = make_user(password_hash=old_hash)
    db_session.add(user)
    await db_session.flush()
    auth = AuthService(db_session, PasswordHasher(cheap_argon2(time_cost=2)), db_settings)

    await auth.login("ana@example.com", PASSWORD, CLIENT)

    assert user.password_hash is not None
    assert user.password_hash != old_hash
    assert "t=2" in user.password_hash


# --- resolve -----------------------------------------------------------------------


async def test_resolve_returns_the_signed_in_user(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    user = await add_user(db_session, hasher, role=Role.STAFF)
    login = await auth.login("ana@example.com", PASSWORD, CLIENT)

    current = await auth.resolve(login.session_token)

    assert current == login.session
    assert current is not None
    assert current.user_id == user.id
    assert current.role == Role.STAFF


async def test_resolve_returns_none_for_an_unknown_token(auth: AuthService) -> None:
    assert await auth.resolve("not-a-real-token") is None


async def test_resolve_ends_a_session_past_its_lifetime(
    auth: AuthService, db_session: AsyncSession
) -> None:
    token = "expired-token"
    now = datetime.now(UTC)
    db_session.add(
        make_session(
            make_user(), token_hash=hash_token(token), expires_at=now - timedelta(seconds=1)
        )
    )
    await db_session.flush()

    assert await auth.resolve(token) is None
    assert await count_sessions(db_session) == 0


async def test_resolve_ends_a_session_idle_too_long(
    auth: AuthService, db_session: AsyncSession, db_settings: Settings
) -> None:
    token = "idle-token"
    idle_since = datetime.now(UTC) - db_settings.session_idle_timeout - timedelta(seconds=1)
    db_session.add(make_session(make_user(), token_hash=hash_token(token), last_seen_at=idle_since))
    await db_session.flush()

    assert await auth.resolve(token) is None
    assert await count_sessions(db_session) == 0


async def test_resolve_ends_the_session_of_a_deactivated_user(
    auth: AuthService, db_session: AsyncSession
) -> None:
    token = "deactivated-token"
    db_session.add(make_session(make_user(is_active=False), token_hash=hash_token(token)))
    await db_session.flush()

    assert await auth.resolve(token) is None
    assert await count_sessions(db_session) == 0


async def test_resolve_records_activity_at_most_once_a_minute(
    auth: AuthService, db_session: AsyncSession
) -> None:
    now = datetime.now(UTC)
    fresh = make_session(
        make_user(), token_hash=hash_token("fresh"), last_seen_at=now - timedelta(seconds=10)
    )
    stale = make_session(
        make_user(email="bob@example.com"),
        token_hash=hash_token("stale"),
        last_seen_at=now - timedelta(minutes=5),
    )
    db_session.add_all([fresh, stale])
    await db_session.flush()
    fresh_seen = fresh.last_seen_at

    await auth.resolve("fresh")
    await auth.resolve("stale")

    assert fresh.last_seen_at == fresh_seen
    assert stale.last_seen_at >= now


# --- logout ------------------------------------------------------------------------


async def test_logout_deletes_the_session(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    await add_user(db_session, hasher)
    login = await auth.login("ana@example.com", PASSWORD, CLIENT)

    await auth.logout(login.session_token)

    assert await count_sessions(db_session) == 0
    assert await auth.resolve(login.session_token) is None


async def test_logging_out_twice_is_harmless(
    auth: AuthService, db_session: AsyncSession, hasher: PasswordHasher
) -> None:
    await add_user(db_session, hasher)
    login = await auth.login("ana@example.com", PASSWORD, CLIENT)

    await auth.logout(login.session_token)
    await auth.logout(login.session_token)

    assert await count_sessions(db_session) == 0
