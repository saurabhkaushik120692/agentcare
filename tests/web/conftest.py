"""Fixtures for the page tests in this folder."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from tests.support.pages import HTML, make_app


@pytest.fixture
async def browser(db_settings: Settings, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """A client that behaves like a browser on plain HTTP: it asks for HTML and keeps cookies.

    cookie_secure=False because the test URL is http://, and a client never sends a
    Secure cookie over plain HTTP (exactly as on a local dev run).
    """
    app = make_app(db_settings.model_copy(update={"cookie_secure": False}), db_session)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", headers=HTML) as client:
        yield client
    await app.state.engine.dispose()
