"""Tests for the AppointmentSlot model against the real test database."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Doctor
from tests.support.factories import make_department, make_doctor, make_slot

pytestmark = pytest.mark.anyio


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 4, hour, minute, tzinfo=UTC)


@pytest.fixture
async def doctor(db_session: AsyncSession) -> Doctor:
    doctor = make_doctor(make_department())
    db_session.add(doctor)
    # 9:00 to 9:30, for every test.
    db_session.add(make_slot(doctor, starts_at=at(9), ends_at=at(9, 30)))
    await db_session.flush()
    return doctor


@pytest.mark.parametrize(
    ("starts_at", "ends_at"),
    [
        (at(9), at(9, 30)),  # the same
        (at(9, 15), at(9, 45)),  # starts during it
        (at(8, 45), at(9, 15)),  # ends during it
        (at(9, 10), at(9, 20)),  # inside it
        (at(8), at(10)),  # around it
    ],
)
async def test_slots_of_a_doctor_must_not_overlap(
    db_session: AsyncSession, doctor: Doctor, starts_at: datetime, ends_at: datetime
) -> None:
    db_session.add(make_slot(doctor, starts_at=starts_at, ends_at=ends_at))

    with pytest.raises(IntegrityError, match="ex_appointment_slots_doctor_id_overlap"):
        await db_session.flush()


async def test_what_does_not_count_as_an_overlap(db_session: AsyncSession, doctor: Doctor) -> None:
    colleague = make_doctor(doctor.department, full_name="Dr. Ravi Shah")
    db_session.add_all(
        [
            make_slot(doctor, starts_at=at(8, 30), ends_at=at(9)),  # just before
            make_slot(doctor, starts_at=at(9, 30), ends_at=at(10)),  # just after
            make_slot(doctor, starts_at=at(9), ends_at=at(9, 30), withdrawn_at=at(8)),
            make_slot(colleague, starts_at=at(9), ends_at=at(9, 30)),
        ]
    )

    await db_session.flush()


@pytest.mark.parametrize("ends_at", [at(11), at(10)])
async def test_a_slot_must_end_after_it_starts(
    db_session: AsyncSession, doctor: Doctor, ends_at: datetime
) -> None:
    db_session.add(make_slot(doctor, starts_at=at(11), ends_at=ends_at))

    with pytest.raises(IntegrityError, match="ck_appointment_slots_ends_after_start"):
        await db_session.flush()
