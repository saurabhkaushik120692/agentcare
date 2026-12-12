"""Alembic's entry point: run by every `alembic` command that touches the database.

Adapted from Alembic's "async" template. Differences from the template:
- the database URL comes from our Settings (.env), not from a config file. Code
  that runs migrations itself (the test fixtures) can pass its own Settings in
  `config.attributes["settings"]`;
- logging uses our own configuration, so migration logs look like app logs;
- target_metadata is our Base.metadata, so `alembic revision --autogenerate` can
  compare the models with the real database.
"""

import asyncio
import importlib

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging
from app.db.base import Base
from app.db.engine import build_database_url

passed_settings: Settings | None = context.config.attributes.get("settings")
if passed_settings is None:
    # Run from the command line: read .env and set up logging ourselves.
    settings = get_settings()
    configure_logging(settings)
else:
    # Run from Python code (the tests): that code already set up logging.
    settings = passed_settings

# Import every model, so each table is registered on Base.metadata before Alembic
# compares it with the database. A model that isn't imported looks "deleted" to
# autogenerate, which would then write a migration that drops its table.
importlib.import_module("app.models")
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it.

    No database connection is made. Useful for reviewing what a migration will do.
    """
    context.configure(
        url=build_database_url(settings),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run the migrations on one open connection, in one transaction.

    Postgres can roll back schema changes (DDL), so a migration that fails half way
    leaves the database exactly as it was.
    """
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Connect with the async driver and run the migrations."""
    # NullPool: open one connection and close it when done. A migration is a
    # one-shot command, so keeping a pool of idle connections would be pointless.
    engine = create_async_engine(build_database_url(settings), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        # Alembic's migration code is synchronous. run_sync() hands it a sync-style
        # connection that runs on top of the async one.
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
