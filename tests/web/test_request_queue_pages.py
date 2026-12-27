"""Tests for the staff's request pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CareRequest,
    Department,
    EscalationReason,
    Intent,
    Role,
    RunStatus,
    Step,
    WorkflowRun,
)
from tests.support.factories import (
    make_care_request,
    make_department,
    make_escalation,
    make_profile,
    make_run,
    make_user,
)
from tests.support.pages import hidden_field, post, sign_in

pytestmark = pytest.mark.anyio

QUEUE = "/requests"
NAV_LINK = 'href="/requests"'


@pytest.fixture
async def staff_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.STAFF)
    return browser


@pytest.fixture
async def care_request(db_session: AsyncSession) -> CareRequest:
    patient = make_profile(
        make_user("pat@example.com", full_name="Pat Patient", phone="+919876543210")
    )
    return make_care_request(patient, description="My knee hurts.\nHelp <me>")


@pytest.fixture
async def run(db_session: AsyncSession, care_request: CareRequest) -> WorkflowRun:
    run = make_run(care_request)
    db_session.add(run)
    await db_session.commit()
    return run


@pytest.fixture
async def cardiology(db_session: AsyncSession) -> Department:
    department = make_department("Cardiology")
    db_session.add(department)
    await db_session.commit()
    return department


async def test_patients_are_refused(browser: AsyncClient, db_session: AsyncSession) -> None:
    await sign_in(browser, db_session, Role.PATIENT)

    for page in (QUEUE, f"{QUEUE}/1"):
        assert (await browser.get(page)).status_code == 403
    assert (await post(browser, f"{QUEUE}/1/triage", version="1")).status_code == 403
    assert NAV_LINK not in (await browser.get("/")).text


@pytest.mark.parametrize("role", [Role.STAFF, Role.DOCTOR, Role.ADMIN])
async def test_everyone_else_sees_the_queue(
    browser: AsyncClient, db_session: AsyncSession, role: Role
) -> None:
    await sign_in(browser, db_session, role)

    assert NAV_LINK in (await browser.get("/")).text
    page = await browser.get(QUEUE)
    assert "Nothing is waiting here." in page.text
    assert "Needs attention" not in page.text


async def test_triage_needs_the_csrf_token(staff_browser: AsyncClient) -> None:
    response = await staff_browser.post(f"{QUEUE}/1/triage", data={"version": "1"})
    assert response.status_code == 403


async def test_triage(staff_browser: AsyncClient, run: WorkflowRun, cardiology: Department) -> None:
    address = f"{QUEUE}/{run.care_request_id}"
    page = await staff_browser.get(QUEUE)
    assert "Pat Patient" in page.text
    assert "Triage (1)" in page.text
    assert f'href="{address}"' in page.text
    page = await staff_browser.get(address)
    assert "My knee hurts.\nHelp &lt;me&gt;</p>" in page.text

    response = await post(
        staff_browser,
        f"{address}/triage",
        version=hidden_field(page, "version"),
        intent="book",
        department_id=str(cardiology.id),
    )

    assert response.status_code == 303
    page = await staff_browser.get(response.headers["location"])
    assert "Triage saved." in page.text
    assert "Ready for scheduling (1)" in page.text
    assert "Pat Patient" not in page.text  # the triage tab is empty now
    page = await staff_browser.get(f"{QUEUE}?step=scheduling")
    assert "A new appointment, Cardiology" in page.text
    page = await staff_browser.get(address)
    assert "Complete triage" not in page.text


async def test_a_wrong_form_keeps_the_choices(
    staff_browser: AsyncClient, run: WorkflowRun, cardiology: Department
) -> None:
    address = f"{QUEUE}/{run.care_request_id}/triage"

    response = await post(staff_browser, address, version="1", intent="book", department_id="")
    assert response.status_code == 400
    assert "Choose the department to book with." in response.text
    assert '<option value="book" selected>' in response.text

    response = await post(
        staff_browser, address, version="1", intent="book", department_id="999999"
    )
    assert response.status_code == 409
    assert "This department is not available." in response.text


async def test_someone_else_was_faster(staff_browser: AsyncClient, run: WorkflowRun) -> None:
    address = f"{QUEUE}/{run.care_request_id}/triage"
    form = {"version": "1", "intent": "documents"}
    assert (await post(staff_browser, address, **form)).status_code == 303

    response = await post(staff_browser, address, **form)

    assert response.status_code == 409
    assert "Someone else has changed this request" in response.text
    assert "Complete triage" not in response.text


async def test_a_possible_emergency_is_on_top_of_every_tab(
    staff_browser: AsyncClient, db_session: AsyncSession, care_request: CareRequest
) -> None:
    run = make_run(care_request, status=RunStatus.ESCALATED)
    db_session.add(make_escalation(run, reason=EscalationReason.EMERGENCY_PHRASE))
    await db_session.commit()

    for step in ("triage", "scheduling", "documents"):
        page = await staff_browser.get(f"{QUEUE}?step={step}")
        assert "Needs attention first (1)" in page.text
        assert "Possible emergency" in page.text

    page = await staff_browser.get(f"{QUEUE}/{run.care_request_id}")
    assert "This may be an emergency." in page.text
    assert 'href="tel:+919876543210"' in page.text
    assert "Complete triage" not in page.text


async def test_a_returned_request_starts_with_the_earlier_choices(
    staff_browser: AsyncClient,
    db_session: AsyncSession,
    care_request: CareRequest,
    cardiology: Department,
) -> None:
    care_request.intent = Intent.BOOK
    care_request.department = cardiology
    run = make_run(care_request, current_step=Step.TRIAGE)
    db_session.add(run)
    await db_session.commit()

    page = await staff_browser.get(f"{QUEUE}/{run.care_request_id}")

    assert '<option value="book" selected>' in page.text
    assert f'<option value="{cardiology.id}" selected>' in page.text


async def test_unknown_addresses(staff_browser: AsyncClient) -> None:
    assert (await staff_browser.get(f"{QUEUE}/999999")).status_code == 404
    assert (await staff_browser.get(f"{QUEUE}?step=nonsense")).status_code == 422


async def test_pages_are_not_cached(staff_browser: AsyncClient, run: WorkflowRun) -> None:
    for page in (QUEUE, f"{QUEUE}/{run.care_request_id}"):
        assert (await staff_browser.get(page)).headers["cache-control"] == "no-store"
