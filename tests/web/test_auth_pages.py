"""Tests for the login, logout and home pages, through HTTP like a browser."""

import re
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import PasswordHasher
from app.main import create_app
from app.models import Role, User, UserSession
from app.web.deps import get_db
from app.web.routes.auth import LOGIN_CSRF_COOKIE, safe_next
from tests.support.factories import make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

PASSWORD = "correct horse battery staple"
SESSION_COOKIE = "agentcare_session"
HTML = {"Accept": "text/html"}


def make_app(settings: Settings, db_session: AsyncSession) -> FastAPI:
    app = create_app(settings)

    async def use_test_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = use_test_session
    # Same algorithm, a fraction of the time (see tests/support/passwords.py).
    app.state.password_hasher = PasswordHasher(cheap_argon2())
    return app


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


@pytest.fixture
async def ana(db_session: AsyncSession) -> User:
    user = make_user(
        "ana@example.com",
        full_name="Ana Patient",
        role=Role.PATIENT,
        password_hash=await PasswordHasher(cheap_argon2()).hash(PASSWORD),
    )
    db_session.add(user)
    await db_session.flush()
    return user


def hidden_field(page: Response, name: str) -> str:
    """Read a hidden <input>'s value from a rendered page."""
    match = re.search(rf'name="{name}" value="([^"]*)"', page.text)
    assert match is not None, f"no hidden field {name!r} in the page"
    return match.group(1)


async def submit_login(
    browser: AsyncClient, email: str, password: str, next_url: str = "/"
) -> Response:
    """Open the login page, then submit its form the way a browser would."""
    page = await browser.get("/login", params={"next": next_url})
    form = {
        "csrf_token": hidden_field(page, "csrf_token"),
        "next": hidden_field(page, "next"),
        "email": email,
        "password": password,
    }
    return await browser.post("/login", data=form)


async def count_sessions(db_session: AsyncSession) -> int:
    return await db_session.scalar(select(func.count()).select_from(UserSession)) or 0


# --- safe_next ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/appointments?week=2", "/appointments?week=2"),
        ("/", "/"),
        (None, "/"),
        ("", "/"),
        ("https://evil.example/", "/"),
        ("//evil.example/", "/"),
        ("/\\evil.example/", "/"),
        ("javascript:alert(1)", "/"),
    ],
)
def test_safe_next_only_allows_paths_on_this_site(target: str | None, expected: str) -> None:
    assert safe_next(target) == expected


# --- login page --------------------------------------------------------------------


async def test_home_sends_anonymous_browsers_to_login(browser: AsyncClient) -> None:
    response = await browser.get("/")

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2F"


async def test_login_page_puts_the_same_token_in_form_and_cookie(browser: AsyncClient) -> None:
    page = await browser.get("/login")

    assert page.status_code == 200
    assert hidden_field(page, "csrf_token") == browser.cookies[LOGIN_CSRF_COOKIE]
    set_cookie = page.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "Path=/login" in set_cookie


async def test_successful_login_sets_the_session_cookie_and_redirects(
    browser: AsyncClient, ana: User, db_session: AsyncSession
) -> None:
    response = await submit_login(browser, "ana@example.com", PASSWORD)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    session_cookie = next(
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(SESSION_COOKIE)
    )
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert "Max-Age=43200" in session_cookie
    assert await count_sessions(db_session) == 1


async def test_after_login_home_greets_the_user(browser: AsyncClient, ana: User) -> None:
    await submit_login(browser, "ana@example.com", PASSWORD)

    home = await browser.get("/")

    assert home.status_code == 200
    assert "Welcome, Ana Patient" in home.text
    assert "Sign out" in home.text


async def test_login_goes_back_to_the_page_that_asked_for_it(
    browser: AsyncClient, ana: User
) -> None:
    response = await submit_login(browser, "ana@example.com", PASSWORD, next_url="/somewhere?x=1")

    assert response.headers["location"] == "/somewhere?x=1"


async def test_login_never_redirects_to_another_site(browser: AsyncClient, ana: User) -> None:
    response = await submit_login(
        browser, "ana@example.com", PASSWORD, next_url="https://evil.example/"
    )

    assert response.headers["location"] == "/"


async def test_wrong_password_shows_the_form_again(
    browser: AsyncClient, ana: User, db_session: AsyncSession
) -> None:
    response = await submit_login(browser, "ana@example.com", "wrong password")

    assert response.status_code == 400
    assert "Email or password is incorrect." in response.text
    # The email is kept so the user doesn't retype it; the password never is.
    assert 'value="ana@example.com"' in response.text
    assert "wrong password" not in response.text
    assert SESSION_COOKIE not in browser.cookies
    assert await count_sessions(db_session) == 0


@pytest.mark.parametrize("form_token", ["", "forged-token"])
async def test_login_without_the_matching_csrf_token_is_refused(
    browser: AsyncClient, ana: User, db_session: AsyncSession, form_token: str
) -> None:
    await browser.get("/login")  # the browser gets a real login-CSRF cookie

    response = await browser.post(
        "/login",
        data={"csrf_token": form_token, "email": "ana@example.com", "password": PASSWORD},
    )

    assert response.status_code == 400
    assert "Your form has expired" in response.text
    assert await count_sessions(db_session) == 0


async def test_login_page_redirects_a_signed_in_user(browser: AsyncClient, ana: User) -> None:
    await submit_login(browser, "ana@example.com", PASSWORD)

    response = await browser.get("/login")

    assert response.status_code == 303
    assert response.headers["location"] == "/"


async def test_session_cookie_is_secure_when_configured(
    db_settings: Settings, db_session: AsyncSession, ana: User
) -> None:
    # Production setting: cookie_secure=True. Set it explicitly: db_settings also reads
    # your .env, where local runs set AGENTCARE_COOKIE_SECURE=false. Use an https://
    # base URL so the client sends the Secure login-CSRF cookie back, as a browser on
    # HTTPS would.
    app = make_app(db_settings.model_copy(update={"cookie_secure": True}), db_session)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://test", headers=HTML) as client:
        response = await submit_login(client, "ana@example.com", PASSWORD)
    await app.state.engine.dispose()

    session_cookie = next(
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(SESSION_COOKIE)
    )
    assert "Secure" in session_cookie


# --- logout ------------------------------------------------------------------------


async def test_logout_ends_the_session(
    browser: AsyncClient, ana: User, db_session: AsyncSession
) -> None:
    await submit_login(browser, "ana@example.com", PASSWORD)
    home = await browser.get("/")

    response = await browser.post("/logout", data={"csrf_token": hidden_field(home, "csrf_token")})

    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert SESSION_COOKIE not in browser.cookies
    assert await count_sessions(db_session) == 0
    assert (await browser.get("/")).status_code == 303


async def test_logout_without_the_csrf_token_is_refused(
    browser: AsyncClient, ana: User, db_session: AsyncSession
) -> None:
    await submit_login(browser, "ana@example.com", PASSWORD)

    response = await browser.post("/logout", data={})

    assert response.status_code == 403
    assert await count_sessions(db_session) == 1


async def test_logout_while_signed_out_goes_to_login(browser: AsyncClient) -> None:
    response = await browser.post("/logout", data={"csrf_token": "anything"})

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
