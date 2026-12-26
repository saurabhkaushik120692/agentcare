"""A password reset and other requests at the same moment, on real connections.

As in test_registration_races.py, the rows are really committed and removed by hand.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.core.context import RequestContext
from app.core.errors import InvalidCredentials, InvalidLink
from app.core.security import PasswordHasher, hash_token, new_token
from app.db.engine import make_session_factory
from app.models import AuditEvent, TokenPurpose, User, UserSession
from app.repositories import UserRepository
from app.schemas.auth import LoginResult
from app.services.auth import AuthService, ClientInfo
from app.services.password_reset import PasswordResetService
from tests.support.factories import make_token, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

HASHER = PasswordHasher(cheap_argon2())
EMAIL = "reset-race@example.com"
OLD_PASSWORD = "the stolen old password"
NEW_PASSWORD = "four quiet green lamps"
TOKEN = new_token()


@pytest.fixture
async def one(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """The first connection. Also saves a user who was sent the reset link TOKEN."""
    async with make_session_factory(db_engine)() as session:
        user = make_user(email=EMAIL, password_hash=await HASHER.hash(OLD_PASSWORD))
        session.add(
            make_token(user, token_hash=hash_token(TOKEN), purpose=TokenPurpose.PASSWORD_RESET)
        )
        await session.commit()
        yield session
        await session.rollback()
        await session.execute(delete(AuditEvent))
        await session.execute(delete(User))
        await session.commit()


@pytest.fixture
async def two(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """The second connection."""
    async with make_session_factory(db_engine)() as session:
        yield session


def reset(db: AsyncSession, password: str = NEW_PASSWORD) -> "asyncio.Future[None]":
    service = PasswordResetService(db, RequestContext(None), HASHER)
    return asyncio.ensure_future(service.reset(TOKEN, password))


def start_login(db: AsyncSession, settings: Settings) -> "asyncio.Task[LoginResult]":
    client = ClientInfo(ip_address=None, user_agent=None)
    return asyncio.create_task(AuthService(db, HASHER, settings).login(EMAIL, OLD_PASSWORD, client))


async def wait_until_blocked(task: "asyncio.Task[LoginResult]") -> None:
    """Give the login time to check the password, and see that it then waits for the lock."""
    await asyncio.sleep(0.2)
    assert not task.done()


async def test_a_login_with_the_old_password_does_not_survive_the_reset(
    one: AsyncSession, two: AsyncSession, db_settings: Settings
) -> None:
    # The reset has begun: it holds the user's lock.
    assert await UserRepository(one).lock_by_email(EMAIL) is not None
    # The thief signs in. The old password is still right when it is checked.
    login = start_login(two, db_settings)
    await wait_until_blocked(login)

    await reset(one)

    with pytest.raises(InvalidCredentials):
        await asyncio.wait_for(login, timeout=5)
    assert await one.scalar(select(func.count()).select_from(UserSession)) == 0


async def test_a_login_survives_a_new_hash_of_the_same_password(
    one: AsyncSession, two: AsyncSession, db_settings: Settings
) -> None:
    # Another login of the same user is replacing a hash made with old settings.
    user = await UserRepository(one).lock_by_email(EMAIL)
    assert user is not None
    login = start_login(two, db_settings)
    await wait_until_blocked(login)

    user.password_hash = await HASHER.hash(OLD_PASSWORD)
    await one.commit()

    assert await asyncio.wait_for(login, timeout=5)


async def test_a_double_click_resets_once(one: AsyncSession, two: AsyncSession) -> None:
    results = await asyncio.gather(
        reset(one, "the first new password"),
        reset(two, "the second new password"),
        return_exceptions=True,
    )

    assert results.count(None) == 1
    assert sum(isinstance(result, InvalidLink) for result in results) == 1
