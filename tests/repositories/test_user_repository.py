"""Tests for UserRepository against the real test database."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import UserRepository
from tests.support.factories import make_user

pytestmark = pytest.mark.anyio


async def test_add_then_get_by_id(db_session: AsyncSession) -> None:
    users = UserRepository(db_session)
    user = make_user()
    users.add(user)
    await db_session.flush()

    assert await users.get(user.id) is user


async def test_get_returns_none_for_an_unknown_id(db_session: AsyncSession) -> None:
    assert await UserRepository(db_session).get(999_999) is None


@pytest.mark.parametrize("typed", ["ana@example.com", "Ana@Example.COM", "ANA@EXAMPLE.COM"])
async def test_get_by_email_ignores_case(db_session: AsyncSession, typed: str) -> None:
    users = UserRepository(db_session)
    user = make_user(email="Ana@example.com")
    users.add(user)
    await db_session.flush()

    assert await users.get_by_email(typed) is user


async def test_get_by_email_returns_none_for_an_unknown_email(db_session: AsyncSession) -> None:
    users = UserRepository(db_session)
    users.add(make_user(email="ana@example.com"))
    await db_session.flush()

    assert await users.get_by_email("bob@example.com") is None
