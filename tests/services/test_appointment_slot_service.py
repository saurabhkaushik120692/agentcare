"""Tests for AppointmentSlotService."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import (
    DoctorUnavailable,
    InvalidPeriod,
    NotFound,
    PermissionDenied,
    SlotStarted,
)
from app.db.engine import make_session_factory
from app.models import (
    AppointmentSlot,
    AuditAction,
    AuditEvent,
    Department,
    Doctor,
    Role,
    User,
)
from app.schemas.appointment_slot import SeriesResult, SlotSeriesForm
from app.services.appointment_slots import AppointmentSlotService, slot_times
from tests.support.factories import make_department, make_doctor, make_slot, make_user

pytestmark = pytest.mark.anyio

ZONE = ZoneInfo("Asia/Kolkata")
EVERY_DAY = [0, 1, 2, 3, 4, 5, 6]


def today() -> date:
    return datetime.now(ZONE).date()


def series(first_day: object = None, **overrides: object) -> SlotSeriesForm:
    """One day, next week unless told otherwise: 9:00, 9:30, 10:00 and 10:30."""
    first_day = first_day or today() + timedelta(days=7)
    fields: dict[str, object] = {
        "first_day": first_day,
        "last_day": first_day,
        "weekdays": EVERY_DAY,
        "from_time": "09:00",
        "to_time": "11:00",
        "minutes": "30",
        **overrides,
    }
    return SlotSeriesForm.model_validate(fields)


@pytest.fixture
async def service(db_session: AsyncSession) -> AppointmentSlotService:
    admin = make_user("admin@example.com", role=Role.ADMIN)
    db_session.add(admin)
    await db_session.commit()
    return AppointmentSlotService(db_session, RequestContext(Actor(admin.id, Role.ADMIN)), ZONE)


@pytest.fixture
async def doctor(db_session: AsyncSession) -> Doctor:
    doctor = make_doctor(make_department())
    db_session.add(doctor)
    await db_session.commit()
    return doctor


async def events(db: AsyncSession) -> Sequence[AuditEvent]:
    return (await db.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()


# --- The form ---

MONDAY = date(2027, 1, 4)


@pytest.mark.parametrize(
    ("field", "overrides"),
    [
        ("first_day", {"first_day": "soon", "last_day": MONDAY}),
        ("last_day", {"last_day": MONDAY - timedelta(days=1)}),
        ("last_day", {"last_day": MONDAY + timedelta(days=92)}),
        ("weekdays", {"weekdays": []}),
        ("weekdays", {"weekdays": ["7"]}),
        ("weekdays", {"weekdays": ["1"]}),  # the only day is a Monday
        ("from_time", {"from_time": "9 o'clock"}),
        ("from_time", {"from_time": "09:00Z"}),
        ("to_time", {"to_time": "09:00"}),
        ("minutes", {"minutes": ""}),
        ("minutes", {"minutes": "7"}),
        ("minutes", {"to_time": "09:20"}),
    ],
)
def test_the_form_blames_one_field(field: str, overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError) as caught:
        series(**{"first_day": MONDAY, **overrides})

    assert [error["loc"][0] for error in caught.value.errors()] == [field]


def test_slot_times_are_the_clinics_and_come_out_in_utc() -> None:
    form = series(MONDAY, last_day=MONDAY + timedelta(days=9), weekdays=["0", "2"], minutes=45)

    # 9:00 in India is 3:30 in UTC. Two slots of 45 minutes fit in two hours.
    first, second, *rest = slot_times(form, ZONE)
    assert first == (
        datetime(2027, 1, 4, 3, 30, tzinfo=UTC),
        datetime(2027, 1, 4, 4, 15, tzinfo=UTC),
    )
    assert second[0] == first[1]
    assert [start.day for start, _ in rest] == [6, 6, 11, 11, 13, 13]


@pytest.mark.parametrize(
    ("day", "count"),
    [
        (date(2027, 3, 28), 2),  # the clocks go from 2:00 to 3:00
        (date(2027, 10, 31), 6),  # the clocks go from 3:00 back to 2:00
    ],
)
def test_when_the_clocks_change_every_slot_still_has_its_length(day: date, count: int) -> None:
    form = series(day, from_time="01:00", to_time="03:00")

    times = list(slot_times(form, ZoneInfo("Europe/Berlin")))

    assert len(times) == count
    assert {end - start for start, end in times} == {timedelta(minutes=30)}


# --- Who may ---


@pytest.mark.parametrize("role", [None, Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_only_admins_may_do_anything(db_session: AsyncSession, role: Role | None) -> None:
    ctx = RequestContext(Actor(1, role) if role else None)
    service = AppointmentSlotService(db_session, ctx, ZONE)

    with pytest.raises(PermissionDenied):
        await service.doctor(1)
    with pytest.raises(PermissionDenied):
        await service.week(1)
    with pytest.raises(PermissionDenied):
        await service.add_series(1, series())
    with pytest.raises(PermissionDenied):
        await service.withdraw(1, 1)


# --- Add ---


async def test_add_and_see_a_series(
    db_session: AsyncSession, service: AppointmentSlotService, doctor: Doctor
) -> None:
    form = series()

    assert await service.add_series(doctor.id, form) == SeriesResult(added=4, skipped=0)

    week = await service.week(doctor.id, form.first_day)
    assert week.doctor.id == doctor.id
    assert [day.day.weekday() for day in week.days] == EVERY_DAY
    [day] = [day for day in week.days if day.slots]
    assert day.day == form.first_day
    assert [slot.starts_at.time() for slot in day.slots] == [
        time(9),
        time(9, 30),
        time(10),
        time(10, 30),
    ]
    assert not any(slot.has_started for slot in day.slots)
    [event] = await events(db_session)
    assert (event.action, event.entity_type, event.entity_id) == (
        AuditAction.SLOTS_ADDED,
        "doctors",
        doctor.id,
    )
    assert event.details == {
        "first_day": str(form.first_day),
        "last_day": str(form.last_day),
        "added": 4,
        "skipped": 0,
    }


async def test_overlapping_slots_are_skipped(
    db_session: AsyncSession, service: AppointmentSlotService, doctor: Doctor
) -> None:
    await service.add_series(doctor.id, series())

    # 9:30, 10:15 and 11:00. Only the last doesn't overlap.
    later = series(from_time="09:30", to_time="11:45", minutes=45)
    assert await service.add_series(doctor.id, later) == SeriesResult(added=1, skipped=2)
    assert await service.add_series(doctor.id, later) == SeriesResult(added=0, skipped=3)

    assert len(await events(db_session)) == 2  # nothing happened the last time


async def test_slots_that_have_started_are_skipped(
    service: AppointmentSlotService, doctor: Doctor
) -> None:
    whole_day = series(today(), from_time="00:00", to_time="23:59", minutes=10)

    result = await service.add_series(doctor.id, whole_day)

    # 00:00 has always started. How many more depends on the time of day.
    assert result.skipped >= 1
    assert result.added + result.skipped == 143
    week = await service.week(doctor.id)
    assert not any(slot.has_started for day in week.days for slot in day.slots)


@pytest.mark.parametrize("days_ahead", [-1, 366])
async def test_the_period_must_be_near(
    service: AppointmentSlotService, doctor: Doctor, days_ahead: int
) -> None:
    with pytest.raises(InvalidPeriod):
        await service.add_series(doctor.id, series(today() + timedelta(days=days_ahead)))


async def test_inactive_doctors_get_no_slots(
    db_session: AsyncSession, service: AppointmentSlotService, doctor: Doctor
) -> None:
    doctor.is_active = False
    await db_session.commit()
    with pytest.raises(DoctorUnavailable):
        await service.add_series(doctor.id, series())

    doctor.is_active, doctor.department.is_active = True, False
    await db_session.commit()
    with pytest.raises(DoctorUnavailable):
        await service.add_series(doctor.id, series())


async def test_unknown_doctor(service: AppointmentSlotService) -> None:
    with pytest.raises(NotFound):
        await service.doctor(999_999)
    with pytest.raises(NotFound):
        await service.week(999_999)
    with pytest.raises(NotFound):
        await service.add_series(999_999, series())


# --- Withdraw ---


async def test_withdraw_one_and_add_it_again(
    db_session: AsyncSession, service: AppointmentSlotService, doctor: Doctor
) -> None:
    form = series()
    await service.add_series(doctor.id, form)
    slot = await db_session.scalar(select(AppointmentSlot).order_by(AppointmentSlot.starts_at))
    assert slot is not None

    assert await service.withdraw(doctor.id, slot.id) == form.first_day
    await service.withdraw(doctor.id, slot.id)  # a double click

    week = await service.week(doctor.id, form.first_day)
    assert slot.id not in [slot.id for day in week.days for slot in day.slots]
    event = (await events(db_session))[-1]
    assert (event.action, event.entity_id) == (AuditAction.SLOT_WITHDRAWN, slot.id)
    assert len(await events(db_session)) == 2
    assert await service.add_series(doctor.id, form) == SeriesResult(added=1, skipped=3)


async def test_what_cannot_be_withdrawn(
    db_session: AsyncSession, service: AppointmentSlotService, doctor: Doctor
) -> None:
    now = datetime.now(UTC)
    running = make_slot(doctor, starts_at=now, ends_at=now + timedelta(minutes=30))
    other_doctors = make_slot(make_doctor(doctor.department, full_name="Dr. Ravi Shah"))
    db_session.add_all([running, other_doctors])
    await db_session.commit()

    with pytest.raises(SlotStarted):
        await service.withdraw(doctor.id, running.id)
    with pytest.raises(NotFound):
        await service.withdraw(doctor.id, other_doctors.id)
    with pytest.raises(NotFound):
        await service.withdraw(doctor.id, 999_999)


# --- Two admins at the same moment ---


@pytest.fixture
async def committed(db_engine: AsyncEngine) -> AsyncIterator[tuple[Actor, int]]:
    """Really committed rows: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        admin = make_user("two-admins@example.com", role=Role.ADMIN)
        doctor = make_doctor(make_department())
        session.add_all([admin, doctor])
        await session.commit()
        yield Actor(admin.id, Role.ADMIN), doctor.id
        for model in (AuditEvent, AppointmentSlot, Doctor, Department, User):
            await session.execute(delete(model))
        await session.commit()


async def test_two_overlapping_series_at_the_same_moment(
    db_engine: AsyncEngine, committed: tuple[Actor, int]
) -> None:
    actor, doctor_id = committed
    factory = make_session_factory(db_engine)
    # Slots of 30 and 45 minutes for ten days, so that they clash in many places.
    last_day = today() + timedelta(days=16)

    async def add(minutes: int) -> SeriesResult:
        async with factory() as session:
            service = AppointmentSlotService(session, RequestContext(actor), ZONE)
            return await service.add_series(
                doctor_id, series(last_day=last_day, to_time="17:00", minutes=minutes)
            )

    one, two = await asyncio.gather(add(30), add(45))

    # Neither fails, and every slot was either added or skipped.
    assert one.added + one.skipped == 10 * 16
    assert two.added + two.skipped == 10 * 10
    async with factory() as session:
        count = await session.scalar(select(func.count()).select_from(AppointmentSlot))
    assert count == one.added + two.added
