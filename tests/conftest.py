"""Shared pytest fixtures, loaded automatically by pytest."""

import os
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

# The app needs a database password to start. Give the tests one, so they also run on
# a machine without a .env file (for example in CI). A real value always wins.
# pytest loads this file before any test module, so this runs before `app.main` is
# imported anywhere. (Importing app.main builds the app, which reads the settings.)
os.environ.setdefault("AGENTCARE_DB_PASSWORD", "test-password")


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that calls a fresh app in memory, without a real server."""
    # Imported here, not at the top, so the line above has already run.
    from app.main import create_app

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
