"""Tests for the admin's slot pages, through HTTP like a browser."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppointmentSlot, Doctor, Role
from tests.support.factories import make_department, make_doctor, make_slot
from tests.support.pages import post, sign_in

pytestmark = pytest.mark.anyio

ZONE = ZoneInfo("Asia/Kolkata")


def next_monday() -> date:
    today = datetime.now(ZONE).date()
    return today + timedelta(days=7 - today.weekday())


def form(**overrides: str | list[str]) -> dict[str, str | list[str]]:
    monday = next_monday()
    return {
        "first_day": str(monday),
        "last_day": str(monday + timedelta(days=6)),
        "weekdays": ["0", "2"],
        "from_time": "09:00",
        "to_time": "10:00",
        "minutes": "30",
        **overrides,
    }


@pytest.fixture
async def admin_browser(browser: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    await sign_in(browser, db_session, Role.ADMIN)
    return browser


@pytest.fixture
async def meera(db_session: AsyncSession) -> Doctor:
    doctor = make_doctor(make_department("Cardiology"), full_name="Dr. Meera Nair")
    db_session.add(doctor)
    await db_session.commit()
    return doctor


@pytest.fixture
def address(meera: Doctor) -> str:
    return f"/admin/doctors/{meera.id}/slots"


@pytest.mark.parametrize("role", [Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_other_roles_are_refused(
    browser: AsyncClient, db_session: AsyncSession, address: str, role: Role
) -> None:
    await sign_in(browser, db_session, role)

    assert (await browser.get(address)).status_code == 403
    assert (await browser.get(f"{address}/new")).status_code == 403
    assert (await post(browser, f"{address}/new", **form())).status_code == 403
    assert (await post(browser, f"{address}/1/withdraw")).status_code == 403


async def test_every_form_needs_the_csrf_token(admin_browser: AsyncClient, address: str) -> None:
    for action in ("new", "1/withdraw"):
        assert (await admin_browser.post(f"{address}/{action}", data=form())).status_code == 403


async def test_add_a_series(admin_browser: AsyncClient, address: str) -> None:
    assert f'href="{address}"' in (await admin_browser.get("/admin/doctors")).text
    assert "no slots in this week" in (await admin_browser.get(address)).text
    empty_form = (await admin_browser.get(f"{address}/new")).text
    assert "Asia/Kolkata" in empty_form
    assert empty_form.count("checked") == 5

    response = await post(admin_browser, f"{address}/new", **form())

    assert response.status_code == 303
    page = (await admin_browser.get(response.headers["location"])).text
    assert "4 slots added." in page
    assert "skipped" not in page
    assert next_monday().strftime("Monday, %d %b") in page
    assert "Wednesday" in page
    assert "Tuesday" not in page
    assert page.count("09:30 to 10:00") == 4  # two days, in the list and on the button

    again = await post(admin_browser, f"{address}/new", **form())
    assert "0 slots added. 4 skipped" in (await admin_browser.get(again.headers["location"])).text


async def test_a_wrong_form_keeps_what_was_typed(admin_browser: AsyncClient, address: str) -> None:
    response = await post(admin_browser, f"{address}/new", **form(from_time="", minutes="45"))

    assert response.status_code == 400
    assert "Enter a time." in response.text
    assert f'value="{next_monday()}"' in response.text
    assert response.text.count("checked") == 2
    assert '<option value="45" selected>' in response.text

    no_days = await post(admin_browser, f"{address}/new", **form(weekdays=[]))
    assert "Choose at least one weekday." in no_days.text


async def test_a_day_in_the_past_is_explained(admin_browser: AsyncClient, address: str) -> None:
    response = await post(
        admin_browser, f"{address}/new", **form(first_day="2020-01-06", last_day="2020-01-12")
    )

    assert response.status_code == 400
    assert "Choose days between today and a year from now." in response.text


async def test_an_inactive_doctor(
    admin_browser: AsyncClient, db_session: AsyncSession, meera: Doctor, address: str
) -> None:
    meera.is_active = False
    await db_session.commit()

    assert "these slots are not offered" in (await admin_browser.get(address)).text
    page = await admin_browser.get(f"{address}/new")
    assert "inactive" in page.text
    assert 'name="first_day"' not in page.text
    assert (await post(admin_browser, f"{address}/new", **form())).status_code == 409


async def test_withdraw(admin_browser: AsyncClient, db_session: AsyncSession, address: str) -> None:
    await post(admin_browser, f"{address}/new", **form())
    slot = await db_session.scalar(select(AppointmentSlot).order_by(AppointmentSlot.starts_at))
    assert slot is not None

    response = await post(admin_browser, f"{address}/{slot.id}/withdraw")

    assert response.headers["location"].startswith(f"{address}?week={next_monday()}")
    page = (await admin_browser.get(response.headers["location"])).text
    assert "Slot withdrawn." in page
    assert f"{address}/{slot.id}/withdraw" not in page


async def test_a_slot_that_has_started_has_no_button(
    admin_browser: AsyncClient, db_session: AsyncSession, meera: Doctor, address: str
) -> None:
    now = datetime.now(UTC)
    slot = make_slot(meera, starts_at=now, ends_at=now + timedelta(minutes=30))
    db_session.add(slot)
    await db_session.commit()

    page = (await admin_browser.get(address)).text

    assert "Started" in page
    assert "withdraw" not in page
    assert (await post(admin_browser, f"{address}/{slot.id}/withdraw")).status_code == 409


async def test_weeks(admin_browser: AsyncClient, address: str) -> None:
    page = (await admin_browser.get(f"{address}?week=2027-01-06")).text
    assert "04 Jan 2027 to 10 Jan 2027" in " ".join(page.split())
    assert "week=2026-12-28" in page
    assert "week=2027-01-11" in page

    this_week = (await admin_browser.get(address)).text
    for wrong in ("yesterday", "0001-01-01", "9999-12-31"):
        assert (await admin_browser.get(f"{address}?week={wrong}")).text == this_week


async def test_unknown_doctor(admin_browser: AsyncClient) -> None:
    address = "/admin/doctors/999999/slots"

    assert (await admin_browser.get(address)).status_code == 404
    assert (await admin_browser.get(f"{address}/new")).status_code == 404
    assert (await post(admin_browser, f"{address}/new", **form())).status_code == 404
