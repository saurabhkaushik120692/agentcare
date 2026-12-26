"""Helpers for tests that use the site through HTTP, like a browser."""

import html
import re
from collections.abc import AsyncIterator

from fastapi import FastAPI
from httpx import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import PasswordHasher
from app.main import create_app
from app.web.deps import get_db
from tests.support.passwords import cheap_argon2

HTML = {"Accept": "text/html"}


def make_app(settings: Settings, db_session: AsyncSession) -> FastAPI:
    app = create_app(settings)

    async def use_test_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = use_test_session
    # Same algorithm, a fraction of the time (see tests/support/passwords.py).
    app.state.password_hasher = PasswordHasher(cheap_argon2())
    return app


def hidden_field(page: Response, name: str) -> str:
    """Read a hidden <input>'s value from a rendered page."""
    match = re.search(rf'name="{name}" value="([^"]*)"', page.text)
    assert match is not None, f"no hidden field {name!r} in the page"
    return html.unescape(match.group(1))
