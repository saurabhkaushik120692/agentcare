"""Tests for the Department model against the real test database."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.support.factories import make_department

pytestmark = pytest.mark.anyio


async def test_a_new_department_is_active_and_needs_no_description(
    db_session: AsyncSession,
) -> None:
    department = make_department()
    db_session.add(department)
    await db_session.flush()

    assert department.is_active is True
    assert department.description is None


async def test_name_is_unique_ignoring_case(db_session: AsyncSession) -> None:
    db_session.add(make_department("Cardiology"))
    await db_session.flush()

    db_session.add(make_department("CARDIOLOGY"))
    with pytest.raises(IntegrityError, match="uq_departments_lower_name"):
        await db_session.flush()


async def test_an_inactive_department_keeps_its_name(db_session: AsyncSession) -> None:
    # Reactivate the old one instead of creating a second "Cardiology".
    db_session.add(make_department("Cardiology", is_active=False))
    await db_session.flush()

    db_session.add(make_department("Cardiology"))
    with pytest.raises(IntegrityError, match="uq_departments_lower_name"):
        await db_session.flush()
