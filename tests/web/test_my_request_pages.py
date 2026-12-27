"""Tests for the patient's request pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import CareRequest, PatientProfile, Role, RunStatus, User, WorkflowRun
from app.services.care_requests import MAX_OPEN_REQUESTS
from tests.support.factories import make_care_request, make_profile, make_run, make_user
from tests.support.pages import post, sign_in

pytestmark = pytest.mark.anyio

LIST = "/my/requests"
NEW = f"{LIST}/new"
KNEE = "My knee hurts after running."
EMERGENCY_BANNER = "Is this an emergency?"


@pytest.fixture
async def patient_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.PATIENT)
    user = (await db_session.scalars(select(User))).one()
    db_session.add(make_profile(user))
    await db_session.commit()
    return browser


async def submit(browser: AsyncClient, description: str) -> Response:
    """Send the form and return the page that the browser is sent to."""
    response = await post(browser, NEW, description=description)
    assert response.status_code == 303
    return await browser.get(response.headers["location"])


@pytest.mark.parametrize("role", [Role.STAFF, Role.DOCTOR, Role.ADMIN])
async def test_other_roles_are_refused(
    browser: AsyncClient, db_session: AsyncSession, role: Role
) -> None:
    await sign_in(browser, db_session, role)

    for page in (LIST, NEW, f"{LIST}/1"):
        assert (await browser.get(page)).status_code == 403
    for action in (NEW, f"{LIST}/1/cancel"):
        assert (await post(browser, action)).status_code == 403
    assert LIST not in (await browser.get("/")).text


async def test_every_form_needs_the_csrf_token(patient_browser: AsyncClient) -> None:
    for action in (NEW, f"{LIST}/1/cancel"):
        response = await patient_browser.post(action, data={"description": KNEE})
        assert response.status_code == 403


async def test_submit_and_follow_a_request(patient_browser: AsyncClient) -> None:
    assert NEW in (await patient_browser.get("/")).text
    assert "not made any requests" in (await patient_browser.get(LIST)).text

    page = await submit(patient_browser, "My knee hurts.\r\nCan I come on <Friday>?")

    assert "We have received your request." in page.text
    assert "Received" in page.text
    assert "My knee hurts.\nCan I come on &lt;Friday&gt;?</p>" in page.text
    assert EMERGENCY_BANNER not in page.text
    assert "My knee hurts." in (await patient_browser.get(LIST)).text


async def test_the_form_always_shows_the_emergency_number(patient_browser: AsyncClient) -> None:
    assert 'href="tel:112"' in (await patient_browser.get(NEW)).text


async def test_an_emergency_shows_the_banner(patient_browser: AsyncClient) -> None:
    page = await submit(patient_browser, "I have chest pain since this morning.")

    assert EMERGENCY_BANNER in page.text
    assert 'href="tel:112"' in page.text


async def test_a_text_that_is_too_short_is_kept(patient_browser: AsyncClient) -> None:
    response = await post(patient_browser, NEW, description="knee <b>")

    assert response.status_code == 400
    assert "Tell us a little more" in response.text
    assert ">knee &lt;b&gt;</textarea>" in response.text


async def test_too_many_open_requests(
    patient_browser: AsyncClient, db_session: AsyncSession
) -> None:
    query = select(PatientProfile).options(joinedload(PatientProfile.user))
    patient = (await db_session.scalars(query)).one()
    for number in range(MAX_OPEN_REQUESTS):
        db_session.add(make_run(make_care_request(patient, description=f"Request number {number}")))
    await db_session.commit()

    response = await post(patient_browser, NEW, description=KNEE)

    assert response.status_code == 409
    assert "too many open requests" in response.text
    assert KNEE in response.text


async def test_cancel(patient_browser: AsyncClient, db_session: AsyncSession) -> None:
    page = await submit(patient_browser, KNEE)
    assert "Cancel request" in page.text
    request = (await db_session.scalars(select(CareRequest))).one()
    action = f"{LIST}/{request.id}/cancel"

    response = await post(patient_browser, action)

    page = await patient_browser.get(response.headers["location"])
    assert "Your request is cancelled." in page.text
    assert "Cancel request" not in page.text

    # The Back button and a second click.
    again = await post(patient_browser, action)
    assert again.status_code == 409
    assert "This is no longer possible." in again.text


async def test_the_reason_why_staff_cancelled(
    patient_browser: AsyncClient, db_session: AsyncSession
) -> None:
    await submit(patient_browser, KNEE)
    run = (await db_session.scalars(select(WorkflowRun))).one()
    run.status = RunStatus.CANCELLED
    run.cancel_reason = "Please see <your> dentist."
    await db_session.commit()

    page = await patient_browser.get(f"{LIST}/{run.care_request_id}")

    assert "Why our staff cancelled it" in page.text
    assert "Please see &lt;your&gt; dentist." in page.text


async def test_somebody_elses_request(
    patient_browser: AsyncClient, db_session: AsyncSession
) -> None:
    run: WorkflowRun = make_run(
        make_care_request(make_profile(make_user("other@example.com")), description="Private words")
    )
    db_session.add(run)
    await db_session.commit()

    page = await patient_browser.get(f"{LIST}/{run.care_request_id}")
    assert page.status_code == 404
    assert "Private words" not in page.text
    assert (await post(patient_browser, f"{LIST}/{run.care_request_id}/cancel")).status_code == 404


async def test_pages_are_not_cached(patient_browser: AsyncClient) -> None:
    await submit(patient_browser, KNEE)

    assert (await patient_browser.get(LIST)).headers["cache-control"] == "no-store"
