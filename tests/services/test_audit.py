"""Tests for audit.record() against the real test database."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import Actor, RequestContext
from app.models import AuditAction, AuditEvent, Role
from app.services import audit
from tests.support.factories import make_user

pytestmark = pytest.mark.anyio

ANONYMOUS = RequestContext(actor=None, request_id="req-12345678")


async def test_records_who_did_what_to_which_record(db_session: AsyncSession) -> None:
    staff = make_user(email="staff@example.com", role=Role.STAFF)
    patient = make_user()
    db_session.add_all([staff, patient])
    await db_session.flush()
    ctx = RequestContext(actor=Actor(staff.id, staff.role), request_id="req-12345678")

    audit.record(
        db_session, ctx, AuditAction.PATIENT_EMAIL_CORRECTED, patient, {"fields": ["email"]}
    )
    await db_session.commit()

    db_session.expunge_all()
    event = (await db_session.scalars(select(AuditEvent))).one()
    assert event.actor_user_id == staff.id
    assert event.action == AuditAction.PATIENT_EMAIL_CORRECTED
    assert (event.entity_type, event.entity_id) == ("users", patient.id)
    assert event.details == {"fields": ["email"]}
    assert event.request_id == "req-12345678"


async def test_actor_is_empty_when_nobody_is_signed_in(db_session: AsyncSession) -> None:
    patient = make_user()
    db_session.add(patient)
    await db_session.flush()

    audit.record(db_session, ANONYMOUS, AuditAction.PATIENT_SELF_REGISTERED, patient)
    await db_session.flush()

    event = (await db_session.scalars(select(AuditEvent))).one()
    assert event.actor_user_id is None
    assert event.details == {}


async def test_event_disappears_when_the_change_is_rolled_back(db_session: AsyncSession) -> None:
    patient = make_user()
    db_session.add(patient)
    await db_session.commit()

    audit.record(db_session, ANONYMOUS, AuditAction.ACCOUNT_ACTIVATED, patient)
    await db_session.flush()
    await db_session.rollback()

    assert await db_session.scalar(select(func.count()).select_from(AuditEvent)) == 0


async def test_refuses_an_entity_that_has_no_id_yet(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="flush"):
        audit.record(db_session, ANONYMOUS, AuditAction.ACCOUNT_ACTIVATED, make_user())


async def test_a_user_in_the_trail_cannot_be_deleted(db_session: AsyncSession) -> None:
    staff = make_user(role=Role.STAFF)
    db_session.add(staff)
    await db_session.commit()
    ctx = RequestContext(actor=Actor(staff.id, staff.role))
    audit.record(db_session, ctx, AuditAction.ACCOUNT_ACTIVATED, staff)
    await db_session.commit()

    await db_session.delete(staff)
    with pytest.raises(IntegrityError, match="fk_audit_events_actor_user_id_users"):
        await db_session.flush()
