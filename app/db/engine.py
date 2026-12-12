"""The database engine (connection pool) and the session factory.

One engine per process: it owns the pool of open connections to Postgres.
One session per unit of work (usually one request or one background job): it
tracks the objects you load and change, and writes them in one transaction on commit.
"""

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def build_database_url(settings: Settings) -> URL:
    """Build the connection URL from the separate settings.

    URL.create escapes special characters (like "@" or "/") in the password, which
    a hand-written "postgresql://user:pass@host/db" string would get wrong.
    """
    return URL.create(
        # "postgresql" picks the dialect (SQL flavour); "asyncpg" picks the async driver.
        drivername="postgresql+asyncpg",
        username=settings.db_user,
        password=settings.db_password.get_secret_value(),
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
    )


def make_engine(settings: Settings) -> AsyncEngine:
    """Create the engine. No connection is opened until the first query."""
    return create_async_engine(
        build_database_url(settings),
        # Test each pooled connection with a cheap ping before handing it out, so a
        # connection that Postgres closed (restart, idle timeout) is replaced
        # instead of failing the request.
        pool_pre_ping=True,
    )


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the factory that opens new sessions on this engine."""
    return async_sessionmaker(
        engine,
        # By default a commit marks every loaded object as stale, and the next
        # attribute read reloads it from the database. In async code that hidden
        # reload is IO without an await, which raises MissingGreenlet. With False,
        # objects keep their values after commit (we can still refresh explicitly).
        expire_on_commit=False,
    )
