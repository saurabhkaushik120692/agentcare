"""Tests for UserTokenRepository against the real test database."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import TokenPurpose, User, UserToken
from app.repositories import UserTokenRepository
from tests.support.factories import make_token, make_user

pytestmark = pytest.mark.anyio


@pytest.fixture
async def committed_token(db_engine: AsyncEngine) -> AsyncIterator[UserToken]:
    """A token that other connections can see. Removed by hand after the test."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        token = make_token(make_user(email="two-clicks@example.com"))
        session.add(token)
        await session.commit()
        yield token
        await session.delete(await session.get_one(User, token.user_id))
        await session.commit()


async def test_a_link_submitted_twice_at_once_works_once(
    db_engine: AsyncEngine, committed_token: UserToken
) -> None:
    now = datetime.now(UTC)
    async with AsyncSession(db_engine) as first, AsyncSession(db_engine) as second:
        lookup = (committed_token.token_hash, TokenPurpose.ACTIVATION, now)
        assert await UserTokenRepository(first).lock_valid(*lookup) is not None

        # The second request starts now and has to wait for the first one's lock.
        waiting = asyncio.create_task(UserTokenRepository(second).lock_valid(*lookup))
        await asyncio.sleep(0.2)
        assert not waiting.done()

        await UserTokenRepository(first).mark_all_used(
            committed_token.user_id, TokenPurpose.ACTIVATION, now
        )
        await first.commit()

        assert await asyncio.wait_for(waiting, timeout=5) is None
