"""Shared pytest fixtures, loaded automatically by pytest."""

import logging
import os
from collections.abc import AsyncIterator, Iterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

from app.core.config import Settings
from app.db.engine import build_database_url
from app.main import create_app
from app.web.deps import get_db
from tests.support.database import rollback_session, run_migrations

# The app needs a database password to start. Give the tests one, so they also run on a machine
# without a .env file (for example in CI). A real value always wins.
os.environ.setdefault("AGENTCARE_DB_PASSWORD", "test-password")

# Same image as compose.yaml, so tests run on the Postgres version we deploy.
POSTGRES_IMAGE = "postgres:18"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every test that needs the test database with `docker`.

    Then `uv run pytest -m "not docker"` runs only the fast tests, without Docker.
    """
    for item in items:
        if "db_settings" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.docker)


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Put the root logger back as it was after every test.

    create_app() calls configure_logging(), which attaches a handler to the stdout
    that pytest is capturing during that test. pytest closes that stream afterwards,
    so a library that logs later (testcontainers cleaning up at exit, say) would
    write to a closed file: "ValueError: I/O operation on closed file".
    """
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that calls a fresh app in memory, without a real server."""
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture(scope="session")
def db_settings() -> Iterator[Settings]:
    """Start a throwaway Postgres in Docker, once per test run, and migrate it.

    The container starts only if some test asks for the database, and is removed
    when the run ends. Your development database is never touched.
    """
    with PostgresContainer(POSTGRES_IMAGE, driver=None) as postgres:
        settings = Settings(
            db_host=postgres.get_container_host_ip(),
            # Docker maps the container's 5432 to a free random port on this machine.
            db_port=postgres.get_exposed_port(5432),
            db_user=postgres.username,
            db_password=SecretStr(postgres.password),
            db_name=postgres.dbname,
        )
        run_migrations(settings)
        yield settings


@pytest.fixture
async def db_engine(db_settings: Settings) -> AsyncIterator[AsyncEngine]:
    """An engine for the test database, made fresh for each test.

    NullPool (no pooling) because every test runs in its own event loop, and a
    pooled asyncpg connection cannot move from one event loop to another.
    """
    engine = create_async_engine(build_database_url(db_settings), poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A database session whose changes are rolled back after the test."""
    async with rollback_session(db_engine) as session:
        yield session


@pytest.fixture
async def db_client(db_settings: Settings, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """An HTTP client for an app that uses the test database.

    Every request gets the test's own db_session, so the test can set up rows,
    call the API, and check the result, all inside the transaction that is rolled
    back at the end.
    """

    async def use_test_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app = create_app(db_settings)
    # FastAPI calls use_test_session wherever a route asks for Depends(get_db).
    app.dependency_overrides[get_db] = use_test_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await app.state.engine.dispose()
