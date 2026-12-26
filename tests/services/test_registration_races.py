"""Two requests for one account at the same moment, on two real connections.

These need rows that are really committed, so they clean up by hand instead of using the
rolled-back db_session.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.context import Actor, RequestContext
from app.core.errors import InvalidLink
from app.core.security import PasswordHasher, hash_token, new_token
from app.db.engine import make_session_factory
from app.models import AuditAction, AuditEvent, Role, User
from app.repositories import UserRepository
from app.services.registration import RegistrationService
from tests.support.factories import make_profile, make_token, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

HASHER = PasswordHasher(cheap_argon2())
TOKEN = new_token()


@pytest.fixture
async def patient_id(db_engine: AsyncEngine) -> AsyncIterator[int]:
    """A committed patient who was sent the activation link TOKEN."""
    async with make_session_factory(db_engine)() as session:
        user = make_user(email="two-requests@example.com")
        profile = make_profile(user)
        session.add_all([profile, make_token(user, token_hash=hash_token(TOKEN))])
        await session.commit()
        yield profile.id
        await session.execute(delete(AuditEvent))
        await session.execute(delete(User))
        await session.commit()


async def wait_until_blocked(task: asyncio.Task[None]) -> None:
    """Give the task time to reach the lock, and check that it is waiting there."""
    await asyncio.sleep(0.2)
    assert not task.done()


async def test_a_double_click_activates_once(db_engine: AsyncEngine, patient_id: int) -> None:
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        results = await asyncio.gather(
            *(
                RegistrationService(db, RequestContext(None), HASHER).activate(TOKEN, password)
                for db, password in ((one, "the first password"), (two, "the second password"))
            ),
            return_exceptions=True,
        )

    # One succeeded (activate returns None), the other found the link already used.
    assert results.count(None) == 1
    assert sum(isinstance(result, InvalidLink) for result in results) == 1
    async with make_session_factory(db_engine)() as check:
        actions = list(await check.scalars(select(AuditEvent.action)))
    assert actions == [AuditAction.ACCOUNT_ACTIVATED]


async def test_a_link_cancelled_while_it_is_being_used_does_not_work(
    db_engine: AsyncEngine, patient_id: int
) -> None:
    async with (
        make_session_factory(db_engine)() as front_desk,
        make_session_factory(db_engine)() as stranger,
    ):
        staff = make_user(email="staff-race@example.com", role=Role.STAFF)
        front_desk.add(staff)
        await front_desk.commit()
        # Staff are half way through correcting the email: they hold the user's lock.
        user = await UserRepository(front_desk).lock_by_email("two-requests@example.com")
        assert user is not None

        activating = asyncio.create_task(
            RegistrationService(stranger, RequestContext(None), HASHER).activate(
                TOKEN, "a stranger's password"
            )
        )
        await wait_until_blocked(activating)
        ctx = RequestContext(Actor(staff.id, staff.role))
        await RegistrationService(front_desk, ctx, HASHER).correct_email(
            patient_id, "corrected@example.com"
        )

        with pytest.raises(InvalidLink):
            await asyncio.wait_for(activating, timeout=5)
        await front_desk.refresh(user)
        assert user.password_hash is None
