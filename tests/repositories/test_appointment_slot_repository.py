"""Tests for AppointmentSlotRepository against the real test database."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import AppointmentSlotRepository
from tests.support.factories import make_department, make_doctor, make_slot

pytestmark = pytest.mark.anyio


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 4, hour, minute, tzinfo=UTC)


async def test_list_open(db_session: AsyncSession) -> None:
    doctor = make_doctor(make_department())
    colleague = make_doctor(doctor.department, full_name="Dr. Ravi Shah")
    second = make_slot(doctor, starts_at=at(11), ends_at=at(12))
    first = make_slot(doctor, starts_at=at(9), ends_at=at(10, 30))  # partly in the period
    db_session.add_all(
        [
            second,
            first,
            make_slot(doctor, starts_at=at(8), ends_at=at(9)),
            # The end is not part of the period.
            make_slot(doctor, starts_at=at(12), ends_at=at(13)),
            make_slot(doctor, starts_at=at(10, 30), ends_at=at(11), withdrawn_at=at(8)),
            make_slot(colleague, starts_at=at(10), ends_at=at(11)),
        ]
    )
    await db_session.flush()

    slots = await AppointmentSlotRepository(db_session).list_open(doctor.id, at(10), at(12))

    assert slots == [first, second]
