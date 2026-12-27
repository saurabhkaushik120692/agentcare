"""Tests for CareRequestService."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import NotFound, PermissionDenied, TooManyOpenRequests
from app.db.engine import make_session_factory
from app.models import (
    AuditEvent,
    CareRequest,
    Escalation,
    EscalationReason,
    Move,
    PatientProfile,
    Role,
    RunStatus,
    Step,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.schemas.care_request import CareRequestForm
from app.services.care_requests import MAX_OPEN_REQUESTS, CareRequestService
from tests.support.factories import make_care_request, make_profile, make_run, make_user

pytestmark = pytest.mark.anyio

KNEE = CareRequestForm(description="My knee hurts after running.")
EMERGENCY = CareRequestForm(description="I have chest pain since this morning.")


@pytest.fixture
async def patient(db_session: AsyncSession) -> PatientProfile:
    patient = make_profile(make_user())
    db_session.add(patient)
    await db_session.commit()
    return patient


@pytest.fixture
def service(db_session: AsyncSession, patient: PatientProfile) -> CareRequestService:
    ctx = RequestContext(Actor(patient.user_id, Role.PATIENT), "request-1")
    return CareRequestService(db_session, ctx)


async def runs(db: AsyncSession) -> Sequence[WorkflowRun]:
    return (await db.scalars(select(WorkflowRun).order_by(WorkflowRun.id))).all()


async def fill_up(db: AsyncSession, patient: PatientProfile) -> None:
    """Give the patient as many open requests as they may have."""
    for number in range(MAX_OPEN_REQUESTS):
        db.add(make_run(make_care_request(patient, description=f"Request number {number}")))
    await db.commit()


@pytest.mark.parametrize("role", [None, Role.STAFF, Role.DOCTOR, Role.ADMIN])
async def test_only_patients_submit_for_themselves(
    db_session: AsyncSession, role: Role | None
) -> None:
    service = CareRequestService(db_session, RequestContext(Actor(1, role) if role else None))

    with pytest.raises(PermissionDenied):
        await service.submit(KNEE)


async def test_submit(
    db_session: AsyncSession, service: CareRequestService, patient: PatientProfile
) -> None:
    request_id = await service.submit(KNEE)

    request = await db_session.get_one(CareRequest, request_id)
    assert request.patient_id == patient.id
    assert request.submitted_by_user_id == patient.user_id
    assert request.description == KNEE.description
    [run] = await runs(db_session)
    assert (run.care_request_id, run.current_step) == (request_id, Step.TRIAGE)
    assert run.status is RunStatus.ACTIVE
    assert await db_session.scalar(select(Escalation)) is None


async def test_an_emergency_is_escalated_by_the_app(
    db_session: AsyncSession, service: CareRequestService, patient: PatientProfile
) -> None:
    await service.submit(EMERGENCY)

    [run] = await runs(db_session)
    assert run.status is RunStatus.ESCALATED
    escalation = (await db_session.scalars(select(Escalation))).one()
    assert escalation.reason is EscalationReason.EMERGENCY_PHRASE
    steps = (await db_session.scalars(select(WorkflowStep).order_by(WorkflowStep.id))).all()
    assert [(step.move, step.actor_user_id) for step in steps] == [
        (Move.SUBMIT, patient.user_id),
        (Move.ESCALATE, None),
    ]


async def test_the_same_text_again_leads_to_the_open_request(
    db_session: AsyncSession, service: CareRequestService
) -> None:
    first = await service.submit(KNEE)

    assert await service.submit(KNEE) == first
    assert len(await runs(db_session)) == 1

    # Once the first one is over, the patient may well need the same thing again.
    await db_session.execute(update(WorkflowRun).values(status=RunStatus.CANCELLED))
    await db_session.commit()
    assert await service.submit(KNEE) != first


async def test_the_limit_on_open_requests(
    db_session: AsyncSession, service: CareRequestService, patient: PatientProfile
) -> None:
    await fill_up(db_session, patient)

    with pytest.raises(TooManyOpenRequests):
        await service.submit(KNEE)
    # An emergency always gets through.
    await service.submit(EMERGENCY)
    assert len(await runs(db_session)) == MAX_OPEN_REQUESTS + 1


async def test_other_patients_and_finished_requests_do_not_count(
    db_session: AsyncSession, service: CareRequestService, patient: PatientProfile
) -> None:
    await fill_up(db_session, patient)
    await db_session.execute(update(WorkflowRun).values(status=RunStatus.COMPLETED))
    other = make_profile(make_user("other@example.com"))
    await fill_up(db_session, other)
    db_session.add(make_run(make_care_request(other, description=KNEE.description)))
    await db_session.commit()

    request = await db_session.get_one(CareRequest, await service.submit(KNEE))

    assert request.patient_id == patient.id


async def test_a_patient_without_a_profile(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.commit()
    ctx = RequestContext(Actor(user.id, Role.PATIENT))

    with pytest.raises(NotFound):
        await CareRequestService(db_session, ctx).submit(KNEE)


async def test_the_patients_words_are_stored_only_in_the_request(
    db_session: AsyncSession, service: CareRequestService, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        await service.submit(EMERGENCY)

    details = [event.details for event in await db_session.scalars(select(AuditEvent))]
    outputs = [step.output for step in await db_session.scalars(select(WorkflowStep))]
    logged = [vars(record) for record in caplog.records]
    assert "chest" not in str((details, outputs, logged))


# --- A double click ---


@pytest.fixture
async def committed_actor(db_engine: AsyncEngine) -> AsyncIterator[Actor]:
    """A really committed patient: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        profile = make_profile(make_user("double-click@example.com"))
        session.add(profile)
        await session.commit()
        yield Actor(profile.user_id, Role.PATIENT)
        for model in (AuditEvent, Escalation, WorkflowStep, WorkflowRun, CareRequest, User):
            await session.execute(delete(model))
        await session.commit()


async def test_a_double_click_saves_one_request(
    db_engine: AsyncEngine, committed_actor: Actor
) -> None:
    ctx = RequestContext(committed_actor)
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        first, second = await asyncio.gather(
            CareRequestService(one, ctx).submit(KNEE), CareRequestService(two, ctx).submit(KNEE)
        )

        assert first == second
        assert len(await runs(one)) == 1
