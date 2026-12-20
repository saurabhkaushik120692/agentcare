"""Tests for the UserToken model against the real test database."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TokenPurpose, UserToken
from tests.support.factories import make_token, make_user, random_token_hash

pytestmark = pytest.mark.anyio


async def test_new_token_is_unused(db_session: AsyncSession) -> None:
    token = make_token(make_user(), purpose=TokenPurpose.PASSWORD_RESET)
    db_session.add(token)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(UserToken, token.id)

    assert loaded.purpose is TokenPurpose.PASSWORD_RESET
    assert loaded.used_at is None


async def test_token_hash_is_unique(db_session: AsyncSession) -> None:
    user = make_user()
    token_hash = random_token_hash()
    db_session.add(make_token(user, token_hash=token_hash))
    await db_session.flush()

    db_session.add(make_token(user, token_hash=token_hash, purpose=TokenPurpose.PASSWORD_RESET))
    with pytest.raises(IntegrityError, match="uq_user_tokens_token_hash"):
        await db_session.flush()


async def test_token_hash_must_be_32_bytes(db_session: AsyncSession) -> None:
    db_session.add(make_token(make_user(), token_hash=b"too-short"))

    with pytest.raises(IntegrityError, match="ck_user_tokens_token_hash_length"):
        await db_session.flush()


async def test_database_rejects_an_unknown_purpose(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()

    insert = text(
        "INSERT INTO user_tokens (user_id, purpose, token_hash, expires_at) "
        "VALUES (:user_id, 'login', :token_hash, now())"
    )
    with pytest.raises(IntegrityError, match="ck_user_tokens_purpose"):
        await db_session.execute(insert, {"user_id": user.id, "token_hash": random_token_hash()})
