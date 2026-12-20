"""Tests for the UserSession model against the real test database."""

from ipaddress import IPv4Address, IPv6Address

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import User, UserSession
from tests.support.factories import make_session, make_user, random_token_hash

pytestmark = pytest.mark.anyio


async def test_session_stores_ip_and_browser(db_session: AsyncSession) -> None:
    session = make_session(
        make_user(), ip_address=IPv4Address("203.0.113.7"), user_agent="Firefox/140.0"
    )
    db_session.add(session)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(UserSession, session.id)

    assert loaded.ip_address == IPv4Address("203.0.113.7")
    assert loaded.user_agent == "Firefox/140.0"
    assert loaded.last_seen_at == loaded.created_at


async def test_ipv6_addresses_are_accepted(db_session: AsyncSession) -> None:
    session = make_session(make_user(), ip_address=IPv6Address("2001:db8::1"))
    db_session.add(session)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(UserSession, session.id)

    assert loaded.ip_address == IPv6Address("2001:db8::1")


async def test_database_rejects_something_that_is_not_an_ip(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()

    # Raw SQL with the value written inline, so it reaches Postgres as text and
    # Postgres itself has to parse it. (Through the ORM, the asyncpg driver would
    # refuse it first, before anything was sent.) A type error, not a constraint:
    # the INET type itself refuses the value.
    insert = text(
        "INSERT INTO user_sessions (user_id, token_hash, csrf_token, ip_address, expires_at) "
        "VALUES (:user_id, :token_hash, 'csrf', 'not-an-ip', now())"
    )
    with pytest.raises(DBAPIError, match="invalid input syntax for type inet"):
        await db_session.execute(insert, {"user_id": user.id, "token_hash": random_token_hash()})


async def test_token_hash_is_unique(db_session: AsyncSession) -> None:
    user = make_user()
    token_hash = random_token_hash()
    db_session.add(make_session(user, token_hash=token_hash))
    await db_session.flush()

    db_session.add(make_session(user, token_hash=token_hash))
    with pytest.raises(IntegrityError, match="uq_user_sessions_token_hash"):
        await db_session.flush()


async def test_token_hash_must_be_32_bytes(db_session: AsyncSession) -> None:
    # As if the code stored the raw cookie value instead of its SHA-256 hash.
    db_session.add(make_session(make_user(), token_hash=b"raw-cookie-value"))

    with pytest.raises(IntegrityError, match="ck_user_sessions_token_hash_length"):
        await db_session.flush()


async def test_user_is_loaded_with_the_session_when_asked(db_session: AsyncSession) -> None:
    session = make_session(make_user("ana@example.com"))
    db_session.add(session)
    await db_session.flush()
    db_session.expunge_all()

    # How the login check will find the session and its user, in one query.
    query = (
        select(UserSession)
        .options(joinedload(UserSession.user))
        .where(UserSession.token_hash == session.token_hash)
    )
    loaded = (await db_session.execute(query)).scalar_one()

    assert loaded.user.email == "ana@example.com"


async def test_reading_an_unloaded_user_raises(db_session: AsyncSession) -> None:
    session = make_session(make_user())
    db_session.add(session)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(UserSession, session.id)

    # lazy="raise": a clear error here instead of a hidden query (ADR 0002).
    with pytest.raises(Exception, match="lazy='raise'"):
        _ = loaded.user


async def test_deleting_a_user_deletes_their_sessions(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add_all([make_session(user), make_session(user)])
    await db_session.flush()

    await db_session.execute(delete(User).where(User.id == user.id))

    remaining = await db_session.scalar(select(func.count()).select_from(UserSession))
    assert remaining == 0
