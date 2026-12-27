"""Tests for the admin's department pages, through HTTP like a browser."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Role
from tests.support.factories import make_department
from tests.support.pages import post, sign_in

pytestmark = pytest.mark.anyio

LIST = "/admin/departments"


@pytest.fixture
async def admin_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.ADMIN)
    return browser


@pytest.fixture
async def cardiology(db_session: AsyncSession) -> Department:
    department = make_department("Cardiology", description="Heart")
    db_session.add(department)
    await db_session.commit()
    return department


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
        assert (await admin_browser.post(action, data={"name": "X"})).status_code == 403


async def test_add_a_department(admin_browser: AsyncClient, db_session: AsyncSession) -> None:
    assert LIST in (await admin_browser.get("/")).text
    assert "no departments yet" in (await admin_browser.get(LIST)).text

    response = await post(admin_browser, f"{LIST}/new", name=" Cardiology ", description="")

    assert response.status_code == 303
    page = await admin_browser.get(response.headers["location"])
    assert "Department added." in page.text
    assert "Cardiology" in page.text
    saved = await db_session.scalar(select(Department))
    assert saved is not None
    assert (saved.name, saved.description) == ("Cardiology", None)


async def test_a_wrong_form_keeps_what_was_typed(admin_browser: AsyncClient) -> None:
    response = await post(admin_browser, f"{LIST}/new", name=" ", description="Heart")

    assert response.status_code == 400
    assert "Enter the department&#39;s name." in response.text
    assert 'value="Heart"' in response.text


@pytest.mark.usefixtures("cardiology")
async def test_a_name_in_use_is_shown_next_to_the_field(admin_browser: AsyncClient) -> None:
    response = await post(admin_browser, f"{LIST}/new", name="cardiology")

    assert response.status_code == 409
    assert "There is already a department with this name." in response.text


async def test_change_a_department(admin_browser: AsyncClient, cardiology: Department) -> None:
    address = f"{LIST}/{cardiology.id}"
    page = await admin_browser.get(address)
    assert 'value="Cardiology"' in page.text
    assert 'value="Heart"' in page.text

    response = await post(admin_browser, address, name="Heart centre", description="Heart")

    assert response.headers["location"] == f"{LIST}?done=saved"
    assert cardiology.name == "Heart centre"


async def test_a_wrong_change_shows_the_form_again(
    admin_browser: AsyncClient, cardiology: Department
) -> None:
    response = await post(admin_browser, f"{LIST}/{cardiology.id}", name="")

    assert response.status_code == 400
    assert "Edit department" in response.text
    assert cardiology.name == "Cardiology"


async def test_deactivate_and_reactivate(
    admin_browser: AsyncClient, cardiology: Department
) -> None:
    address = f"{LIST}/{cardiology.id}"

    response = await post(admin_browser, f"{address}/deactivate")
    assert not cardiology.is_active
    assert "Inactive" in (await admin_browser.get(response.headers["location"])).text
    assert "Reactivate" in (await admin_browser.get(address)).text

    await post(admin_browser, f"{address}/reactivate")
    assert cardiology.is_active


@pytest.mark.parametrize("department_id", ["999999", str(2**63 - 1)])
async def test_unknown_department(admin_browser: AsyncClient, department_id: str) -> None:
    assert (await admin_browser.get(f"{LIST}/{department_id}")).status_code == 404
    assert (await post(admin_browser, f"{LIST}/{department_id}", name="X")).status_code == 404


async def test_names_are_escaped(admin_browser: AsyncClient) -> None:
    response = await post(admin_browser, f"{LIST}/new", name="<script>alert(1)</script>")

    assert "<script>alert" not in (await admin_browser.get(response.headers["location"])).text
