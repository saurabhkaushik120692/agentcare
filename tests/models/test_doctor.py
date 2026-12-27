"""Tests for the Doctor model against the real test database."""

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Doctor
from tests.support.factories import make_department, make_doctor

pytestmark = pytest.mark.anyio


async def test_a_new_doctor_is_active_and_belongs_to_a_department(
    db_session: AsyncSession,
) -> None:
    department = make_department()
    doctor = make_doctor(department)
    # Adding the doctor also adds the department it points to (SQLAlchemy's "cascade").
    db_session.add(doctor)
    await db_session.flush()

    assert doctor.is_active is True
    assert doctor.department_id == department.id


async def test_two_doctors_may_have_the_same_name(db_session: AsyncSession) -> None:
    department = make_department()
    db_session.add_all([make_doctor(department), make_doctor(department)])
    await db_session.flush()


async def test_rejects_an_unknown_department(db_session: AsyncSession) -> None:
    db_session.add(Doctor(full_name="Dr. Nobody", department_id=999_999))

    with pytest.raises(IntegrityError, match="fk_doctors_department_id_departments"):
        await db_session.flush()


async def test_a_department_with_doctors_cannot_be_deleted(db_session: AsyncSession) -> None:
    department = make_department()
    db_session.add(make_doctor(department))
    await db_session.flush()

    with pytest.raises(IntegrityError, match="fk_doctors_department_id_departments"):
        await db_session.execute(delete(Department).where(Department.id == department.id))
