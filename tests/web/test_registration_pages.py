"""Tests for the sign-up and activation pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, new_token
from app.models import EmailKind, EmailOutbox, User
from tests.support.factories import make_token, make_user
from tests.support.pages import hidden_field

pytestmark = pytest.mark.anyio

PASSWORD = "four quiet green lamps"
FORM = {
    "full_name": "Ana Patient",
    "email": "ana@example.com",
    "phone": "98765 43210",
    "date_of_birth": "1990-01-31",
}


async def submit_sign_up(browser: AsyncClient, **changes: str) -> Response:
    """Open the sign-up page, then submit its form."""
    page = await browser.get("/register")
    form = {**FORM, **changes, "csrf_token": hidden_field(page, "csrf_token")}
    return await browser.post("/register", data=form)


async def count_users(db_session: AsyncSession) -> int:
    return await db_session.scalar(select(func.count()).select_from(User)) or 0


# --- Sign-up -----------------------------------------------------------------------


async def test_sign_up_saves_the_patient_and_says_check_your_email(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    response = await submit_sign_up(browser)

    assert response.status_code == 303
    assert response.headers["location"] == "/register/check-email"
    assert "Check your email" in (await browser.get("/register/check-email")).text
    user = (await db_session.scalars(select(User))).one()
    assert user.phone == "+919876543210"  # read as an Indian number
    assert await db_session.scalar(select(EmailOutbox.kind)) is EmailKind.ACTIVATION


async def test_the_answer_is_the_same_for_an_email_that_has_an_account(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    new = await submit_sign_up(browser, email="new@example.com")
    db_session.add(make_user(email="ana@example.com", password_hash="a-hash"))
    await db_session.commit()

    existing = await submit_sign_up(browser, email="ana@example.com")

    assert existing.status_code == new.status_code
    assert existing.headers["location"] == new.headers["location"]
    assert existing.text == new.text


async def test_mistakes_are_shown_next_to_their_fields_and_the_rest_is_kept(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    response = await submit_sign_up(
        browser, full_name='Ana "<script>"', email="ana@", phone="123", date_of_birth=""
    )

    assert response.status_code == 400
    assert "Enter an email address like name@example.com." in response.text
    assert "Enter a valid phone number" in response.text
    assert "Enter a complete date." in response.text
    assert "Value error" not in response.text
    # What was typed comes back, escaped: it can't become part of the page's HTML.
    assert 'value="Ana &#34;&lt;script&gt;&#34;"' in response.text
    assert await count_users(db_session) == 0


async def test_sign_up_without_the_matching_csrf_token_is_refused(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    await browser.get("/register")  # the browser gets a real cookie

    response = await browser.post("/register", data={**FORM, "csrf_token": "forged"})

    assert response.status_code == 400
    assert "Your form has expired" in response.text
    assert await count_users(db_session) == 0


# --- Activation --------------------------------------------------------------------


@pytest.fixture
async def link_token(db_session: AsyncSession) -> str:
    """The token from an activation link sent to ana@example.com."""
    token = new_token()
    db_session.add(make_token(make_user(), token_hash=hash_token(token)))
    await db_session.commit()
    return token


async def submit_password(
    browser: AsyncClient, token: str, password: str, again: str | None = None
) -> Response:
    return await browser.post(
        "/activate",
        data={
            "token": token,
            "password": password,
            "password_again": password if again is None else again,
        },
    )


async def test_from_the_link_to_the_home_page(browser: AsyncClient, link_token: str) -> None:
    page = await browser.get("/activate", params={"token": link_token})
    assert page.status_code == 200
    # Opened a second time (a mail scanner, say), the link still works.
    page = await browser.get("/activate", params={"token": link_token})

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
    # Someone who is signed in has no use for the sign-up form.
    assert (await browser.get("/register")).headers["location"] == "/"


async def test_the_page_with_the_secret_link_is_not_leaked_or_cached(
    browser: AsyncClient, link_token: str
) -> None:
    page = await browser.get("/activate", params={"token": link_token})

    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    # A mistyped address may belong to a stranger: don't tell them whose account it is.
    assert "Ana Patient" not in page.text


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

    opened = await browser.get("/activate", params={"token": link_token})
    submitted = await submit_password(browser, link_token, "another long password")

    for response in (opened, submitted):
        assert response.status_code == 400
        assert "This link is no longer valid" in response.text


async def test_a_link_without_a_token(browser: AsyncClient) -> None:
    assert "This link is no longer valid" in (await browser.get("/activate")).text
