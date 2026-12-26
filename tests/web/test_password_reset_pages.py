"""Tests for the forgotten password pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, new_token
from app.models import EmailKind, EmailOutbox, TokenPurpose
from tests.support.factories import make_session, make_token, make_user
from tests.support.pages import hidden_field

pytestmark = pytest.mark.anyio

PASSWORD = "four quiet green lamps"


async def ask_for_link(browser: AsyncClient, email: str) -> Response:
    """Open the page from the login page's link, then submit its form."""
    assert 'href="/forgot-password"' in (await browser.get("/login")).text
    page = await browser.get("/forgot-password")
    form = {"csrf_token": hidden_field(page, "csrf_token"), "email": email}
    return await browser.post("/forgot-password", data=form)


async def count_emails(db_session: AsyncSession) -> int:
    return await db_session.scalar(select(func.count()).select_from(EmailOutbox)) or 0


async def submit_password(
    browser: AsyncClient, token: str, password: str, again: str | None = None
) -> Response:
    form = {
        "token": token,
        "password": password,
        "password_again": password if again is None else again,
    }
    return await browser.post("/reset-password", data=form)


# --- Asking for a link ---


async def test_the_answer_is_the_same_with_and_without_an_account(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(make_user(password_hash="a-hash"))
    await db_session.commit()

    unknown = await ask_for_link(browser, "nobody@example.com")
    assert await count_emails(db_session) == 0
    known = await ask_for_link(browser, " ana@example.com ")
    assert await db_session.scalar(select(EmailOutbox.kind)) is EmailKind.PASSWORD_RESET

    assert known.status_code == unknown.status_code == 303
    assert known.headers["location"] == unknown.headers["location"]
    page = await browser.get(known.headers["location"])
    assert "Check your email" in page.text


async def test_a_mistyped_email_is_shown_again(browser: AsyncClient) -> None:
    response = await ask_for_link(browser, "ana@")

    assert response.status_code == 400
    assert "Enter an email address like name@example.com." in response.text
    assert 'value="ana@"' in response.text


async def test_asking_without_the_matching_csrf_token_is_refused(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(make_user(password_hash="a-hash"))
    await db_session.commit()
    await browser.get("/forgot-password")  # the browser gets a real cookie

    response = await browser.post(
        "/forgot-password", data={"csrf_token": "forged", "email": "ana@example.com"}
    )

    assert response.status_code == 400
    assert "Your form has expired" in response.text
    assert await count_emails(db_session) == 0


# --- Using the link ---


@pytest.fixture
async def link_token(db_session: AsyncSession) -> str:
    """The token from a reset link sent to ana@example.com."""
    token = new_token()
    user = make_user(password_hash="a-hash")
    db_session.add(
        make_token(user, token_hash=hash_token(token), purpose=TokenPurpose.PASSWORD_RESET)
    )
    await db_session.commit()
    return token


async def test_from_the_link_to_the_home_page(browser: AsyncClient, link_token: str) -> None:
    page = await browser.get("/reset-password", params={"token": link_token})
    assert page.status_code == 200
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    assert "Ana Patient" not in page.text

    saved = await submit_password(browser, hidden_field(page, "token"), PASSWORD)
    assert saved.status_code == 303
    login = await browser.get(saved.headers["location"])
    assert "Your password is saved" in login.text

    signed_in = await browser.post(
        "/login",
        data={
            "csrf_token": hidden_field(login, "csrf_token"),
            "email": "ana@example.com",
            "password": PASSWORD,
        },
    )
    assert signed_in.status_code == 303
    assert "Welcome, Ana Patient" in (await browser.get("/")).text


async def test_a_reset_signs_out_this_browser_too(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    session_token, link = new_token(), new_token()
    user = make_user(password_hash="a-hash")
    db_session.add_all(
        [
            make_session(user, token_hash=hash_token(session_token)),
            make_token(user, token_hash=hash_token(link), purpose=TokenPurpose.PASSWORD_RESET),
        ]
    )
    await db_session.commit()
    browser.cookies.set("agentcare_session", session_token)
    assert (await browser.get("/")).status_code == 200
    # Someone who is signed in may use the page, to change their password.
    assert (await browser.get("/forgot-password")).status_code == 200

    await submit_password(browser, link, PASSWORD)

    assert (await browser.get("/")).headers["location"].startswith("/login")


@pytest.mark.parametrize(
    ("password", "again", "message"),
    [
        (PASSWORD, "four quiet green lampz", "The two passwords are not the same."),
        ("too short", "too short", "Use at least 15 characters."),
    ],
)
async def test_a_refused_password_can_be_tried_again(
    browser: AsyncClient, link_token: str, password: str, again: str, message: str
) -> None:
    response = await submit_password(browser, link_token, password, again)

    assert response.status_code == 400
    assert message in response.text
    assert password not in response.text
    retry = await submit_password(browser, hidden_field(response, "token"), PASSWORD)
    assert retry.status_code == 303


async def test_a_used_link_shows_how_to_get_a_new_one(
    browser: AsyncClient, link_token: str
) -> None:
    await submit_password(browser, link_token, PASSWORD)

    opened = await browser.get("/reset-password", params={"token": link_token})
    submitted = await submit_password(browser, link_token, "another long password")

    for response in (opened, submitted, await browser.get("/reset-password")):
        assert response.status_code == 400
        assert "This link is no longer valid" in response.text
        assert 'href="/forgot-password"' in response.text


async def test_the_two_kinds_of_link_do_not_work_on_each_others_page(
    browser: AsyncClient, db_session: AsyncSession, link_token: str
) -> None:
    activation = new_token()
    db_session.add(make_token(make_user("new@example.com"), token_hash=hash_token(activation)))
    await db_session.commit()

    for path, token in (("/activate", link_token), ("/reset-password", activation)):
        assert (await browser.get(path, params={"token": token})).status_code == 400
