"""Helpers for tests that use the site through HTTP, like a browser."""

import html
import re
from collections.abc import AsyncIterator

from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import PasswordHasher, hash_token, new_token
from app.main import create_app
from app.models import Role
from app.web.deps import get_db
from tests.support.factories import make_session, make_user
from tests.support.passwords import cheap_argon2

HTML = {"Accept": "text/html"}
CSRF_TOKEN = "the-session-csrf-token"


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


async def sign_in(browser: AsyncClient, db_session: AsyncSession, role: Role) -> None:
    """Give the browser a session cookie, without going through the login page."""
    token = new_token()
    user = make_user(f"{role}@example.com", full_name="Sam Staff", role=role, password_hash="x")
    db_session.add(make_session(user, token_hash=hash_token(token), csrf_token=CSRF_TOKEN))
    await db_session.commit()
    browser.cookies.set("agentcare_session", token)


async def post(browser: AsyncClient, path: str, **form: str | list[str]) -> Response:
    """Send a form as the user from sign_in(). A list sends its field several times."""
    return await browser.post(path, data={"csrf_token": CSRF_TOKEN, **form})
