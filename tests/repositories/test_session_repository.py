"""Tests for SessionRepository against the real test database."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserSession
from app.repositories import SessionRepository
from tests.support.factories import make_session, make_user, random_token_hash

pytestmark = pytest.mark.anyio


async def test_get_with_user_loads_the_user_in_the_same_query(db_session: AsyncSession) -> None:
    session = make_session(make_user(email="ana@example.com"))
    db_session.add(session)
    await db_session.flush()
    # Forget every loaded object, so the next query really goes to the database.
    db_session.expunge_all()

    loaded = await SessionRepository(db_session).get_with_user(session.token_hash)

    assert loaded is not None
    # Would raise if the user had not been loaded (lazy="raise").
    assert loaded.user.email == "ana@example.com"


async def test_get_with_user_returns_none_for_an_unknown_token(db_session: AsyncSession) -> None:
    db_session.add(make_session(make_user()))
    await db_session.flush()

    assert await SessionRepository(db_session).get_with_user(random_token_hash()) is None


async def test_delete_by_token_hash_removes_only_that_session(db_session: AsyncSession) -> None:
    user = make_user()
    kept, deleted = make_session(user), make_session(user)
    db_session.add_all([kept, deleted])
    await db_session.flush()

    assert await SessionRepository(db_session).delete_by_token_hash(deleted.token_hash) is True

    remaining = await db_session.scalars(select(UserSession.id))
    assert list(remaining) == [kept.id]


async def test_delete_by_token_hash_returns_false_when_nothing_matched(
    db_session: AsyncSession,
) -> None:
    db_session.add(make_session(make_user()))
    await db_session.flush()

    assert await SessionRepository(db_session).delete_by_token_hash(random_token_hash()) is False
    assert await db_session.scalar(select(func.count()).select_from(UserSession)) == 1
