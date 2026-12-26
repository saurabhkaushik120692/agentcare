"""Tests for the PatientProfile model against the real test database."""

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PatientProfile, Role
from tests.support.factories import make_profile, make_user

pytestmark = pytest.mark.anyio


async def test_profile_remembers_who_registered_the_patient(db_session: AsyncSession) -> None:
    staff = make_user(email="staff@example.com", role=Role.STAFF)
    db_session.add(staff)
    await db_session.flush()
    profile = make_profile(make_user(), registered_by_user_id=staff.id)
    db_session.add(profile)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(PatientProfile, profile.id)

    assert loaded.registered_by_user_id == staff.id
    assert loaded.user_id != staff.id
    assert loaded.date_of_birth == date(1990, 1, 31)


async def test_a_user_has_at_most_one_profile(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add_all([make_profile(user), make_profile(user)])

    with pytest.raises(IntegrityError, match="uq_patient_profiles_user_id"):
        await db_session.flush()


async def test_rejects_an_impossible_date_of_birth(db_session: AsyncSession) -> None:
    db_session.add(make_profile(make_user(), date_of_birth=date(198, 5, 1)))

    with pytest.raises(IntegrityError, match="ck_patient_profiles_date_of_birth_plausible"):
        await db_session.flush()
