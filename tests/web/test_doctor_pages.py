"""Tests for the admin's doctor pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Doctor, Role
from tests.support.factories import make_department, make_doctor
from tests.support.pages import post, sign_in

pytestmark = pytest.mark.anyio

LIST = "/admin/doctors"


@pytest.fixture
async def admin_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.ADMIN)
    return browser


@pytest.fixture
async def cardiology(db_session: AsyncSession) -> Department:
    department = make_department("Cardiology")
    db_session.add(department)
    await db_session.commit()
    return department


@pytest.fixture
async def meera(db_session: AsyncSession, cardiology: Department) -> Doctor:
    doctor = make_doctor(cardiology, full_name="Dr. Meera Nair")
    db_session.add(doctor)
    await db_session.commit()
    return doctor


PAGES = [LIST, f"{LIST}/new", f"{LIST}/1"]
ACTIONS = [f"{LIST}/new", f"{LIST}/1", f"{LIST}/1/deactivate", f"{LIST}/1/reactivate"]


@pytest.mark.parametrize("role", [Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_other_roles_are_refused(
    browser: AsyncClient, db_session: AsyncSession, role: Role
) -> None:
    await sign_in(browser, db_session, role)

    for page in PAGES:
        assert (await browser.get(page)).status_code == 403
    for action in ACTIONS:
        assert (await post(browser, action)).status_code == 403
    assert LIST not in (await browser.get("/")).text


async def test_every_form_needs_the_csrf_token(admin_browser: AsyncClient) -> None:
    for action in ACTIONS:
        assert (await admin_browser.post(action, data={"full_name": "X"})).status_code == 403


async def test_without_departments_the_page_says_what_to_do(admin_browser: AsyncClient) -> None:
    page = await admin_browser.get(f"{LIST}/new")

    assert "Add a department first" in page.text
    assert 'name="full_name"' not in page.text


async def test_add_a_doctor(admin_browser: AsyncClient, cardiology: Department) -> None:
    assert LIST in (await admin_browser.get("/")).text
    assert "no doctors yet" in (await admin_browser.get(LIST)).text
    assert (
        f'<option value="{cardiology.id}">Cardiology</option>'
        in (await admin_browser.get(f"{LIST}/new")).text
    )

    response = await post(
        admin_browser,
        f"{LIST}/new",
        full_name="Dr. Meera Nair",
        department_id=str(cardiology.id),
    )

    assert response.status_code == 303
    page = await admin_browser.get(response.headers["location"])
    assert "Doctor added." in page.text
    assert "Dr. Meera Nair" in page.text
    assert "Cardiology" in page.text


async def test_a_wrong_form_keeps_what_was_typed(
    admin_browser: AsyncClient, cardiology: Department
) -> None:
    no_department = await post(admin_browser, f"{LIST}/new", full_name="Dr. Meera Nair")
    assert no_department.status_code == 400
    assert "Choose a department." in no_department.text
    assert 'value="Dr. Meera Nair"' in no_department.text

    no_name = await post(admin_browser, f"{LIST}/new", department_id=str(cardiology.id))
    assert no_name.status_code == 400
    assert "Enter the doctor&#39;s name." in no_name.text
    assert f'<option value="{cardiology.id}" selected>' in no_name.text


async def test_clashes_are_shown_next_to_their_field(
    admin_browser: AsyncClient, db_session: AsyncSession, meera: Doctor
) -> None:
    form = {"full_name": meera.full_name, "department_id": str(meera.department_id)}

    taken = await post(admin_browser, f"{LIST}/new", **form)
    assert taken.status_code == 409
    assert "already has a doctor with this name" in taken.text

    meera.department.is_active = False
    await db_session.commit()
    closed = await post(admin_browser, f"{LIST}/new", **{**form, "full_name": "Dr. New"})
    assert closed.status_code == 409


async def test_a_department_deactivated_meanwhile_is_explained(
    admin_browser: AsyncClient, db_session: AsyncSession, meera: Doctor
) -> None:
    closed = make_department("Dermatology", is_active=False)
    db_session.add(closed)
    await db_session.commit()

    response = await post(
        admin_browser,
        f"{LIST}/{meera.id}",
        full_name=meera.full_name,
        department_id=str(closed.id),
    )

    assert response.status_code == 409
    assert "This department is not available." in response.text


async def test_change_a_doctor(admin_browser: AsyncClient, meera: Doctor) -> None:
    address = f"{LIST}/{meera.id}"
    page = await admin_browser.get(address)
    assert 'value="Dr. Meera Nair"' in page.text
    assert f'<option value="{meera.department_id}" selected>Cardiology</option>' in page.text

    response = await post(
        admin_browser,
        address,
        full_name="Dr. Meera Iyer",
        department_id=str(meera.department_id),
    )

    assert response.headers["location"] == f"{LIST}?done=saved"
    assert meera.full_name == "Dr. Meera Iyer"


async def test_the_form_still_offers_the_doctors_inactive_department(
    admin_browser: AsyncClient, db_session: AsyncSession, meera: Doctor
) -> None:
    meera.department.is_active = False
    await db_session.commit()

    assert "selected>Cardiology (inactive)<" in (await admin_browser.get(f"{LIST}/{meera.id}")).text
    assert "(inactive)" in (await admin_browser.get(LIST)).text


async def test_deactivate_and_reactivate(admin_browser: AsyncClient, meera: Doctor) -> None:
    address = f"{LIST}/{meera.id}"

    response = await post(admin_browser, f"{address}/deactivate")
    assert not meera.is_active
    assert "Inactive" in (await admin_browser.get(response.headers["location"])).text
    assert "Reactivate" in (await admin_browser.get(address)).text

    await post(admin_browser, f"{address}/reactivate")
    assert meera.is_active


async def test_unknown_doctor(admin_browser: AsyncClient, cardiology: Department) -> None:
    form = {"full_name": "X", "department_id": str(cardiology.id)}

    assert (await admin_browser.get(f"{LIST}/999999")).status_code == 404
    assert (await post(admin_browser, f"{LIST}/999999", **form)).status_code == 404
