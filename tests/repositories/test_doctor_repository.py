"""Tests for DoctorRepository against the real test database."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import DoctorRepository
from tests.support.factories import make_department, make_doctor

pytestmark = pytest.mark.anyio


async def test_list_all_is_alphabetical_with_departments_loaded(db_session: AsyncSession) -> None:
    cardiology = make_department("Cardiology")
    db_session.add_all(
        [
            make_doctor(make_department("Dermatology"), full_name="Dr. Ravi Shah"),
            make_doctor(cardiology, full_name="Dr. Meera Nair", is_active=False),
        ]
    )
    await db_session.flush()
    # Forget the objects, so that the departments must really come from the query.
    db_session.expunge_all()

    doctors = await DoctorRepository(db_session).list_all()

    assert [(doctor.full_name, doctor.department.name) for doctor in doctors] == [
        ("Dr. Meera Nair", "Cardiology"),
        ("Dr. Ravi Shah", "Dermatology"),
    ]
