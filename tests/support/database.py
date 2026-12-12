"""Test database helpers: migrations and the rollback-per-test session."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def run_migrations(settings: Settings) -> None:
    """Apply every Alembic migration to the database described by `settings`.

    Same as `alembic upgrade head`, so the tests also prove that the migrations run
    on an empty database. (Base.metadata.create_all() would be faster, but it would
    test the models, not the migrations that production actually runs.)
    """
    config = Config(toml_file=PYPROJECT)
    # migrations/env.py reads this instead of the .env file.
    config.attributes["settings"] = settings
    command.upgrade(config, "head")


@asynccontextmanager
async def rollback_session(engine: AsyncEngine) -> AsyncGenerator[AsyncSession]:
    """A session whose work is always undone at the end, even after commit().

    How it works:
    1. Open one connection and BEGIN an outer transaction on it.
    2. Bind the session to that connection with join_transaction_mode=
       "create_savepoint": every session.commit() or rollback() now only ends a
       SAVEPOINT inside the outer transaction, never the transaction itself.
    3. At the end, roll back the outer transaction. Everything the test (and the
       services it called) wrote disappears, so the next test starts clean.
    """
    async with engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            # Same as the app's session factory (app/db/engine.py).
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()
