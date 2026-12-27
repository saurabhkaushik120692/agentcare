"""Tests for the CareRequest model against the real test database."""

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Intent, User
from tests.support.factories import make_care_request, make_department, make_profile, make_user

pytestmark = pytest.mark.anyio


async def test_a_new_request_has_no_intent_or_department(db_session: AsyncSession) -> None:
    request = make_care_request(make_profile(make_user()))
    db_session.add(request)
    await db_session.flush()

    assert request.intent is None
    assert request.department_id is None
    assert request.submitted_by_user_id == request.patient.user_id


async def test_booking_needs_a_department(db_session: AsyncSession) -> None:
    patient = make_profile(make_user())
    db_session.add(make_care_request(patient, intent=Intent.BOOK, department=make_department()))
    # The other intents don't.
    db_session.add(make_care_request(patient, intent=Intent.CANCEL))
    await db_session.flush()

    db_session.add(make_care_request(patient, intent=Intent.BOOK))
    with pytest.raises(IntegrityError, match="ck_care_requests_book_has_department"):
        await db_session.flush()


async def test_a_patient_with_requests_cannot_be_deleted(db_session: AsyncSession) -> None:
    patient = make_profile(make_user())
    staff = make_user("staff@example.com")
    db_session.add(make_care_request(patient, submitted_by=staff))
    await db_session.flush()

    # Deleting a user also deletes their profile, and that is where it stops.
    with pytest.raises(IntegrityError, match="fk_care_requests_patient_id_patient_profiles"):
        await db_session.execute(delete(User).where(User.id == patient.user_id))
