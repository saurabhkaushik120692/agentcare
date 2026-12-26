"""Tests for the staff's patient pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, new_token
from app.models import EmailOutbox, EmailStatus, PatientProfile, Role, User
from app.services.registration import EMAIL_COOLDOWN
from tests.support.factories import make_email, make_profile, make_session, make_user

pytestmark = pytest.mark.anyio

CSRF_TOKEN = "the-session-csrf-token"
FORM = {
    "full_name": "Wendy Walkin",
    "email": "wendy@example.com",
    "email_again": "Wendy@example.com ",  # only the case and a space differ: fine
    "phone": "98765 43210",
    "date_of_birth": "1960-06-15",
}


async def sign_in(browser: AsyncClient, db_session: AsyncSession, role: Role) -> None:
    """Give the browser a session cookie, without going through the login page."""
    token = new_token()
    user = make_user(f"{role}@example.com", full_name="Sam Staff", role=role, password_hash="x")
    db_session.add(make_session(user, token_hash=hash_token(token), csrf_token=CSRF_TOKEN))
    await db_session.commit()
    browser.cookies.set("agentcare_session", token)


@pytest.fixture
async def staff_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.STAFF)
    return browser


@pytest.fixture
async def ana(db_session: AsyncSession) -> PatientProfile:
    """A patient who has not activated their account, and whose email was sent."""
    profile = make_profile(make_user(phone="+919876543210"))
    db_session.add(make_email(profile.user, status=EmailStatus.SENT, sent_at=func.now()))
    db_session.add(profile)
    await db_session.commit()
    return profile


async def post(browser: AsyncClient, path: str, **form: str) -> Response:
    return await browser.post(path, data={"csrf_token": CSRF_TOKEN, **form})


async def let_cooldown_pass(db_session: AsyncSession) -> None:
    await db_session.execute(
        update(EmailOutbox).values(created_at=EmailOutbox.created_at - EMAIL_COOLDOWN)
    )
    await db_session.commit()


async def count(db_session: AsyncSession, model: type[User] | type[EmailOutbox]) -> int:
    return await db_session.scalar(select(func.count()).select_from(model)) or 0


# --- Who may come in ---------------------------------------------------------------

PAGES = ["/patients", "/patients/new", "/patients/1"]
ACTIONS = ["/patients/new", "/patients/1/resend", "/patients/1/email"]


async def test_patients_may_not_open_or_use_any_of_it(
    browser: AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(browser, db_session, Role.PATIENT)

    for path in PAGES:
        assert (await browser.get(path)).status_code == 403, path
    for path in ACTIONS:
        assert (await post(browser, path)).status_code == 403, path
    assert 'href="/patients"' not in (await browser.get("/")).text


async def test_nobody_signed_in_goes_to_the_login_page(browser: AsyncClient) -> None:
    for path in PAGES:
        assert (await browser.get(path)).headers["location"].startswith("/login?next=")
    for path in ACTIONS:
        # Not back to the action afterwards: a browser would open it with GET, which fails.
        assert (await post(browser, path)).headers["location"] == "/login"


@pytest.mark.parametrize("path", ACTIONS)
async def test_every_action_needs_the_csrf_token(staff_browser: AsyncClient, path: str) -> None:
    response = await staff_browser.post(path, data={**FORM, "csrf_token": "forged"})

    assert response.status_code == 403
    assert "Your form has expired" in response.text


@pytest.mark.parametrize("role", [Role.STAFF, Role.DOCTOR, Role.ADMIN])
async def test_staff_find_the_link_in_the_navigation(
    browser: AsyncClient, db_session: AsyncSession, role: Role
) -> None:
    await sign_in(browser, db_session, role)

    assert 'href="/patients"' in (await browser.get("/")).text
    assert (await browser.get("/patients")).status_code == 200


# --- Search ------------------------------------------------------------------------


async def test_search_links_to_the_patient(staff_browser: AsyncClient, ana: PatientProfile) -> None:
    page = await staff_browser.get("/patients", params={"q": "98765 43210"})

    assert f'href="/patients/{ana.id}"' in page.text
    assert "31 Jan 1990" in page.text
    assert "Not activated yet" in page.text
    # Shared computers: no copy may stay in the browser after signing out.
    assert page.headers["cache-control"] == "no-store"


async def test_search_without_a_match_offers_to_register(staff_browser: AsyncClient) -> None:
    page = await staff_browser.get("/patients", params={"q": "<b>nobody</b>"})

    assert "No patient matches “&lt;b&gt;nobody&lt;/b&gt;”" in page.text
    assert "register a new patient" in page.text


async def test_the_search_page_starts_empty(
    staff_browser: AsyncClient, ana: PatientProfile
) -> None:
    page = await staff_browser.get("/patients")

    assert "Ana Patient" not in page.text
    assert "No patient matches" not in page.text


# --- Register a walk-in ------------------------------------------------------------


async def test_register_a_walk_in(staff_browser: AsyncClient) -> None:
    response = await post(staff_browser, "/patients/new", **FORM)

    assert response.status_code == 303
    page = await staff_browser.get(response.headers["location"])
    assert "Patient registered." in page.text
    assert "Wendy Walkin" in page.text
    assert "+919876543210" in page.text
    assert "At the front desk" in page.text
    assert "Not activated yet" in page.text
    assert "The email is on its way." in page.text


async def test_all_mistakes_are_shown_together(
    staff_browser: AsyncClient, db_session: AsyncSession
) -> None:
    users = await count(db_session, User)
    form = {**FORM, "phone": "12", "email_again": "windy@example.com"}

    response = await post(staff_browser, "/patients/new", **form)

    assert response.status_code == 400
    assert "Enter a valid phone number" in response.text
    assert "The two email addresses are not the same." in response.text
    assert 'value="Wendy Walkin"' in response.text
    assert await count(db_session, User) == users


async def test_an_email_in_use_links_to_that_patient(
    staff_browser: AsyncClient, ana: PatientProfile
) -> None:
    form = {**FORM, "email": "ana@example.com", "email_again": "ana@example.com"}

    response = await post(staff_browser, "/patients/new", **form)

    assert response.status_code == 409
    assert "This email address already belongs to an account." in response.text
    assert f'href="/patients/{ana.id}"' in response.text


async def test_an_email_of_a_colleague_has_no_patient_to_link_to(
    staff_browser: AsyncClient,
) -> None:
    form = {**FORM, "email": "staff@example.com", "email_again": "staff@example.com"}

    response = await post(staff_browser, "/patients/new", **form)

    assert response.status_code == 409
    assert "Open that patient" not in response.text


# --- One patient -------------------------------------------------------------------


@pytest.mark.parametrize("patient_id", ["999999", "0", "99999999999999999999", "abc"])
async def test_unknown_patient(staff_browser: AsyncClient, patient_id: str) -> None:
    response = await staff_browser.get(f"/patients/{patient_id}")

    assert response.status_code in {404, 422}


@pytest.mark.parametrize(
    ("email", "text"),
    [
        ({"attempts": 1}, "The email is on its way."),
        ({"attempts": 1, "last_error": "SMTPConnectError"}, "The email has not gone out yet."),
        ({"status": EmailStatus.FAILED, "last_error": "X"}, "The email could not be sent."),
        ({"status": EmailStatus.SENT, "sent_at": func.now()}, "Link sent just now."),
    ],
)
async def test_the_page_says_how_the_email_is_doing(
    staff_browser: AsyncClient, db_session: AsyncSession, email: dict[str, object], text: str
) -> None:
    profile = make_profile(make_user())
    db_session.add_all([profile, make_email(profile.user, **email)])
    await db_session.commit()

    assert text in (await staff_browser.get(f"/patients/{profile.id}")).text


async def test_an_active_patient_has_no_activation_forms(
    staff_browser: AsyncClient, db_session: AsyncSession
) -> None:
    profile = make_profile(make_user(password_hash="a-hash"))
    db_session.add(profile)
    await db_session.commit()

    page = await staff_browser.get(f"/patients/{profile.id}")

    assert "Active" in page.text
    assert "Resend link" not in page.text
    assert "Correct email" not in page.text


async def test_resend(
    staff_browser: AsyncClient, db_session: AsyncSession, ana: PatientProfile
) -> None:
    too_soon = await post(staff_browser, f"/patients/{ana.id}/resend")
    assert too_soon.status_code == 409
    assert "Please wait before resending." in too_soon.text
    assert "Ana Patient" in too_soon.text  # still the patient's page

    await let_cooldown_pass(db_session)
    response = await post(staff_browser, f"/patients/{ana.id}/resend")

    assert response.status_code == 303
    page = await staff_browser.get(response.headers["location"])
    assert "We are emailing the patient a new link." in page.text
    assert await count(db_session, EmailOutbox) == 2


async def test_correct_email(staff_browser: AsyncClient, ana: PatientProfile) -> None:
    response = await post(
        staff_browser,
        f"/patients/{ana.id}/email",
        email="anna@example.com",
        email_again="anna@example.com",
    )

    assert response.status_code == 303
    page = await staff_browser.get(response.headers["location"])
    assert "Email address corrected." in page.text
    assert "anna@example.com" in page.text
    assert "ana@example.com" not in page.text


@pytest.mark.parametrize(
    ("email", "again", "status", "message"),
    [
        ("anna@", "anna@", 400, "Enter an email address like name@example.com."),
        ("anna@example.com", "", 400, "The two email addresses are not the same."),
        ("ana@example.com", "ana@example.com", 409, "This is already the patient"),
        ("staff@example.com", "staff@example.com", 409, "already belongs to an account."),
    ],
)
async def test_a_correction_that_is_refused(
    staff_browser: AsyncClient,
    ana: PatientProfile,
    email: str,
    again: str,
    status: int,
    message: str,
) -> None:
    response = await post(
        staff_browser, f"/patients/{ana.id}/email", email=email, email_again=again
    )

    assert response.status_code == status
    assert message in response.text
    assert f'value="{email}"' in response.text  # what was typed is kept


async def test_an_unknown_done_code_shows_nothing(
    staff_browser: AsyncClient, ana: PatientProfile
) -> None:
    page = await staff_browser.get(f"/patients/{ana.id}", params={"done": "<b>paid</b>"})

    assert "paid" not in page.text
    assert "alert-success" not in page.text
