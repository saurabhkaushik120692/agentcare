"""Tests for DepartmentRepository against the real test database."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import DepartmentRepository
from tests.support.factories import make_department

pytestmark = pytest.mark.anyio


async def test_get_by_name_ignores_case(db_session: AsyncSession) -> None:
    department = make_department("Cardiology")
    db_session.add(department)
    await db_session.flush()
    departments = DepartmentRepository(db_session)

    assert await departments.get_by_name("cardiology") is department
    assert await departments.get_by_name("Cardio") is None


async def test_list_all_is_alphabetical_and_includes_inactive(db_session: AsyncSession) -> None:
    db_session.add_all(
        [
            make_department("Orthopaedics"),
            make_department("dermatology"),
            make_department("Cardiology", is_active=False),
        ]
    )
    await db_session.flush()

    names = [department.name for department in await DepartmentRepository(db_session).list_all()]

    assert names == ["Cardiology", "dermatology", "Orthopaedics"]
