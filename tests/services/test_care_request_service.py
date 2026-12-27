"""Tests for CareRequestService."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import InvalidMove, NotFound, PermissionDenied, TooManyOpenRequests
from app.db.engine import make_session_factory
from app.models import (
    AuditEvent,
    CareRequest,
    Escalation,
    EscalationReason,
    Intent,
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
from tests.support.factories import (
    make_care_request,
    make_department,
    make_profile,
    make_run,
    make_user,
)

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
    with pytest.raises(PermissionDenied):
        await service.list_mine()
    with pytest.raises(PermissionDenied):
        await service.get_mine(1)
    with pytest.raises(PermissionDenied):
        await service.cancel_mine(1)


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


# --- Staff, for a patient ---


@pytest.fixture
async def staff(db_session: AsyncSession) -> User:
    user = make_user("staff@example.com", role=Role.STAFF)
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.fixture
def staff_service(db_session: AsyncSession, staff: User) -> CareRequestService:
    return CareRequestService(db_session, RequestContext(Actor(staff.id, Role.STAFF)))


async def test_staff_submit_for_a_patient(
    db_session: AsyncSession,
    staff_service: CareRequestService,
    service: CareRequestService,
    patient: PatientProfile,
    staff: User,
) -> None:
    request_id = await staff_service.submit_for(patient.id, KNEE)

    request = await db_session.get_one(CareRequest, request_id)
    assert (request.patient_id, request.submitted_by_user_id) == (patient.id, staff.id)
    step = (await db_session.scalars(select(WorkflowStep))).one()
    assert step.actor_user_id == staff.id
    # It is the patient's own request, like any other. The same text leads to it.
    assert (await service.get_mine(request_id)).by_staff
    assert await service.submit(KNEE) == request_id


async def test_the_emergency_check_covers_what_staff_write(
    db_session: AsyncSession, staff_service: CareRequestService, patient: PatientProfile
) -> None:
    await staff_service.submit_for(patient.id, EMERGENCY)

    [run] = await runs(db_session)
    assert run.status is RunStatus.ESCALATED


async def test_the_limit_does_not_apply_to_staff(
    db_session: AsyncSession, staff_service: CareRequestService, patient: PatientProfile
) -> None:
    await fill_up(db_session, patient)

    await staff_service.submit_for(patient.id, KNEE)

    assert len(await runs(db_session)) == MAX_OPEN_REQUESTS + 1


async def test_only_staff_submit_for_others(
    service: CareRequestService, staff_service: CareRequestService, patient: PatientProfile
) -> None:
    with pytest.raises(PermissionDenied):
        await service.submit_for(patient.id, KNEE)
    with pytest.raises(NotFound):
        await staff_service.submit_for(999_999, KNEE)


# --- Follow and cancel ---


async def test_list_mine_shows_the_newest_first_and_nobody_elses(
    db_session: AsyncSession, service: CareRequestService
) -> None:
    other = make_profile(make_user("other@example.com"))
    db_session.add(make_run(make_care_request(other)))
    await db_session.commit()
    first = await service.submit(KNEE)
    second = await service.submit(EMERGENCY)

    mine = await service.list_mine()

    assert [(request.id, request.status_text) for request in mine] == [
        (second, "Being checked by our staff"),
        (first, "Received"),
    ]


async def test_the_latest_run_counts(
    db_session: AsyncSession, service: CareRequestService, patient: PatientProfile
) -> None:
    request = make_care_request(
        patient, intent=Intent.BOOK, department=make_department("Cardiology")
    )
    db_session.add(make_run(request, status=RunStatus.FAILED))
    await db_session.flush()
    db_session.add(make_run(request, current_step=Step.SCHEDULING))
    await db_session.commit()

    assert len(await service.list_mine()) == 1
    detail = await service.get_mine(request.id)
    assert detail.status_text == "Waiting for an appointment"
    assert detail.department_name == "Cardiology"
    assert detail.is_open
    assert not detail.by_staff


async def test_an_emergency_shows_until_it_is_resolved(service: CareRequestService) -> None:
    request_id = await service.submit(EMERGENCY)
    assert (await service.get_mine(request_id)).is_emergency

    await service.cancel_mine(request_id)

    assert not (await service.get_mine(request_id)).is_emergency


async def test_cancel(db_session: AsyncSession, service: CareRequestService) -> None:
    request_id = await service.submit(KNEE)

    await service.cancel_mine(request_id)

    detail = await service.get_mine(request_id)
    assert (detail.status_text, detail.is_open) == ("Cancelled", False)
    with pytest.raises(InvalidMove):
        await service.cancel_mine(request_id)


async def test_somebody_elses_request_is_not_found(
    db_session: AsyncSession, service: CareRequestService
) -> None:
    run = make_run(make_care_request(make_profile(make_user("other@example.com"))))
    db_session.add(run)
    await db_session.commit()

    for request_id in (run.care_request_id, 999_999):
        with pytest.raises(NotFound):
            await service.get_mine(request_id)
        with pytest.raises(NotFound):
            await service.cancel_mine(request_id)
    assert run.status is RunStatus.ACTIVE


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
