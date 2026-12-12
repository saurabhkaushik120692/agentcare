"""Tests for the test database fixtures themselves.

If these fail, every database test after them would give misleading results.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.database import rollback_session

pytestmark = pytest.mark.anyio


async def table_exists(engine: AsyncEngine, name: str) -> bool:
    async with engine.connect() as connection:
        result = await connection.execute(text("SELECT to_regclass(:name)"), {"name": name})
        return result.scalar_one() is not None


async def test_migrations_have_run(db_engine: AsyncEngine) -> None:
    # Alembic creates this table to remember which migration the database is at.
    assert await table_exists(db_engine, "alembic_version")


async def test_session_can_query(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("SELECT 1"))

    assert result.scalar_one() == 1


async def test_committed_work_is_rolled_back_after_the_test(db_engine: AsyncEngine) -> None:
    async with rollback_session(db_engine) as session:
        await session.execute(text("CREATE TABLE rollback_probe (id int)"))
        await session.execute(text("INSERT INTO rollback_probe VALUES (1)"))
        await session.commit()  # what a service does at the end of a use case

        # After the commit the row is still visible inside the test...
        count = await session.execute(text("SELECT count(*) FROM rollback_probe"))
        assert count.scalar_one() == 1

    # ...and once the test's session ends, it is gone, table and all.
    assert not await table_exists(db_engine, "rollback_probe")


async def test_session_is_usable_after_a_rollback(db_session: AsyncSession) -> None:
    # A service that catches an error and rolls back must not break the test's
    # session: the rollback only ends a savepoint.
    await db_session.rollback()

    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar_one() == 1
