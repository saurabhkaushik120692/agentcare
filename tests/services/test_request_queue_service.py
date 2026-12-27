"""Tests for RequestQueueService."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import (
    AlreadyChanged,
    DepartmentUnavailable,
    InvalidMove,
    NotFound,
    PermissionDenied,
)
from app.db.engine import make_session_factory
from app.models import (
    AuditAction,
    AuditEvent,
    CareRequest,
    Department,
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
from app.schemas.request_queue import NoteForm, TriageForm
from app.services import request_queue
from app.services.request_queue import RequestQueueService
from tests.support.factories import (
    make_care_request,
    make_department,
    make_escalation,
    make_profile,
    make_run,
    make_user,
)

pytestmark = pytest.mark.anyio

NOTE = NoteForm(note="Please have a look")


@pytest.fixture
async def patient(db_session: AsyncSession) -> PatientProfile:
    patient = make_profile(make_user(full_name="Pat Patient"))
    db_session.add(patient)
    await db_session.commit()
    return patient


@pytest.fixture
async def cardiology(db_session: AsyncSession) -> Department:
    department = make_department("Cardiology")
    db_session.add(department)
    await db_session.commit()
    return department


@pytest.fixture
async def staff(db_session: AsyncSession) -> User:
    user = make_user("staff@example.com", role=Role.STAFF)
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.fixture
def service(db_session: AsyncSession, staff: User) -> RequestQueueService:
    return RequestQueueService(db_session, RequestContext(Actor(staff.id, Role.STAFF)))


async def save_run(
    db: AsyncSession, patient: PatientProfile, step: Step = Step.TRIAGE, **overrides: object
) -> WorkflowRun:
    run = make_run(make_care_request(patient), current_step=step, **overrides)
    db.add(run)
    await db.commit()
    return run


@pytest.mark.parametrize("role", [None, Role.PATIENT])
async def test_patients_are_refused(db_session: AsyncSession, role: Role | None) -> None:
    service = RequestQueueService(db_session, RequestContext(Actor(1, role) if role else None))

    with pytest.raises(PermissionDenied):
        await service.queue(Step.TRIAGE)
    with pytest.raises(PermissionDenied):
        await service.get(1)
    with pytest.raises(PermissionDenied):
        await service.department_choices()
    with pytest.raises(PermissionDenied):
        form = TriageForm(intent=Intent.DOCUMENTS, department_id=None)
        await service.triage(1, form, seen_version=1)
    with pytest.raises(PermissionDenied):
        await service.escalate(1, NOTE, seen_version=1)
    with pytest.raises(PermissionDenied):
        await service.resume(1, NOTE, seen_version=1)
    with pytest.raises(PermissionDenied):
        await service.return_to_triage(1, seen_version=1)
    with pytest.raises(PermissionDenied):
        await service.cancel(1, NOTE, seen_version=1)


# --- The queue ---


async def test_each_step_has_its_own_list_the_oldest_first(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    first = await save_run(db_session, patient)
    second = await save_run(db_session, patient)
    scheduling = await save_run(db_session, patient, Step.SCHEDULING)
    for status in (RunStatus.CANCELLED, RunStatus.COMPLETED, RunStatus.FAILED):
        await save_run(db_session, patient, status=status)

    queue = await service.queue(Step.TRIAGE)

    assert [item.id for item in queue.waiting.items] == [
        first.care_request_id,
        second.care_request_id,
    ]
    assert queue.waiting.items[0].patient_name == "Pat Patient"
    assert queue.waiting.total == 2
    assert queue.counts == {Step.TRIAGE: 2, Step.SCHEDULING: 1}
    assert queue.escalated.total == 0
    [item] = (await service.queue(Step.SCHEDULING)).waiting.items
    assert item.id == scheduling.care_request_id


async def test_possible_emergencies_come_before_older_concerns(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    concern = await save_run(db_session, patient, Step.SCHEDULING, status=RunStatus.ESCALATED)
    db_session.add(make_escalation(concern))
    await db_session.commit()
    emergency = await save_run(db_session, patient, status=RunStatus.ESCALATED)
    db_session.add(make_escalation(emergency, reason=EscalationReason.EMERGENCY_PHRASE))
    await db_session.commit()

    queue = await service.queue(Step.TRIAGE)

    assert [(item.id, item.escalation_reason) for item in queue.escalated.items] == [
        (emergency.care_request_id, EscalationReason.EMERGENCY_PHRASE),
        (concern.care_request_id, EscalationReason.STAFF_CONCERN),
    ]
    assert queue.waiting.items == []


async def test_a_long_queue_is_cut_off_but_counted(
    db_session: AsyncSession,
    service: RequestQueueService,
    patient: PatientProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(request_queue, "QUEUE_LIMIT", 1)
    for _ in range(2):
        await save_run(db_session, patient)

    waiting = (await service.queue(Step.TRIAGE)).waiting

    assert (len(waiting.items), waiting.total) == (1, 2)


# --- Triage ---


async def test_triage(
    db_session: AsyncSession,
    service: RequestQueueService,
    patient: PatientProfile,
    cardiology: Department,
    staff: User,
) -> None:
    run = await save_run(db_session, patient)
    before = await service.get(run.care_request_id)
    assert before.can_triage

    form = TriageForm(intent=Intent.BOOK, department_id=cardiology.id)
    await service.triage(before.id, form, seen_version=before.version)

    after = await service.get(before.id)
    assert (after.status_text, after.can_triage) == ("Ready for scheduling", False)
    assert after.intent is Intent.BOOK
    assert after.department is not None
    assert after.department.id == cardiology.id
    step = (await db_session.scalars(select(WorkflowStep))).one()
    assert (step.move, step.actor_user_id) == (Move.COMPLETE_STEP, staff.id)
    assert step.output == {"intent": "book", "department_id": cardiology.id}


async def test_help_with_documents_skips_scheduling(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient)

    form = TriageForm(intent=Intent.DOCUMENTS, department_id=None)
    await service.triage(run.care_request_id, form, seen_version=run.version)

    assert run.current_step is Step.DOCUMENTS


async def test_an_old_page_changes_nothing(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient)
    old_version = run.version
    form = TriageForm(intent=Intent.DOCUMENTS, department_id=None)
    await service.triage(run.care_request_id, form, seen_version=old_version)

    form = TriageForm(intent=Intent.CANCEL, department_id=None)
    with pytest.raises(AlreadyChanged):
        await service.triage(run.care_request_id, form, seen_version=old_version)

    assert (await service.get(run.care_request_id)).intent is Intent.DOCUMENTS


@pytest.mark.parametrize(
    ("step", "status"),
    [
        (Step.SCHEDULING, RunStatus.ACTIVE),  # would complete the scheduling
        (Step.TRIAGE, RunStatus.ESCALATED),
        (Step.TRIAGE, RunStatus.CANCELLED),
    ],
)
async def test_only_a_request_in_triage_can_be_triaged(
    db_session: AsyncSession,
    service: RequestQueueService,
    patient: PatientProfile,
    step: Step,
    status: RunStatus,
) -> None:
    run = await save_run(db_session, patient, step, status=status)

    form = TriageForm(intent=Intent.DOCUMENTS, department_id=None)
    with pytest.raises(InvalidMove):
        await service.triage(run.care_request_id, form, seen_version=run.version)

    assert (run.current_step, run.status) == (step, status)
    assert (await service.get(run.care_request_id)).intent is None


async def test_the_department_must_be_active(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    closed = make_department("Closed", is_active=False)
    db_session.add(closed)
    run = await save_run(db_session, patient)

    assert await service.department_choices() == []
    for department_id in (closed.id, 999_999):
        form = TriageForm(intent=Intent.BOOK, department_id=department_id)
        with pytest.raises(DepartmentUnavailable):
            await service.triage(run.care_request_id, form, seen_version=run.version)
    assert run.current_step is Step.TRIAGE


async def test_unknown_request(service: RequestQueueService) -> None:
    with pytest.raises(NotFound):
        await service.get(999_999)


# --- Pause, resume, send back, cancel ---


async def test_pause_and_resume(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient, Step.SCHEDULING)
    request_id = run.care_request_id

    await service.escalate(request_id, NOTE, seen_version=1)

    paused = await service.get(request_id)
    assert paused.moves == {Move.RESUME, Move.CANCEL}
    assert (paused.escalation_reason, paused.escalation_note) == (
        EscalationReason.STAFF_CONCERN,
        NOTE.note,
    )

    await service.resume(request_id, NoteForm(note="All fine"), seen_version=2)

    resumed = await service.get(request_id)
    assert resumed.status_text == "Ready for scheduling"  # the step it was paused at
    assert resumed.moves == {Move.ESCALATE, Move.RETURN_TO_TRIAGE, Move.CANCEL}
    assert resumed.escalation_reason is None
    [past] = resumed.past_escalations
    assert (past.note, past.resolution_note) == (NOTE.note, "All fine")


async def test_return_to_triage_keeps_the_choices(
    db_session: AsyncSession,
    service: RequestQueueService,
    patient: PatientProfile,
    cardiology: Department,
) -> None:
    run = await save_run(db_session, patient)
    form = TriageForm(intent=Intent.BOOK, department_id=cardiology.id)
    await service.triage(run.care_request_id, form, seen_version=1)

    await service.return_to_triage(run.care_request_id, seen_version=2)

    detail = await service.get(run.care_request_id)
    assert detail.can_triage
    assert detail.intent is Intent.BOOK
    assert detail.department is not None


async def test_cancel(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient)

    await service.cancel(run.care_request_id, NOTE, seen_version=1)

    detail = await service.get(run.care_request_id)
    assert (detail.status_text, detail.cancel_reason) == ("Triage, cancelled", NOTE.note)
    assert detail.moves == set()
    with pytest.raises(InvalidMove):
        await service.cancel(run.care_request_id, NOTE, seen_version=2)


async def test_what_staff_write_stays_out_of_the_audit_log_and_history(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient)
    await service.escalate(run.care_request_id, NOTE, seen_version=1)
    await service.cancel(run.care_request_id, NOTE, seen_version=2)

    events = (await db_session.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()
    assert [event.action for event in events] == [
        AuditAction.REQUEST_ESCALATED,
        AuditAction.REQUEST_CANCELLED,
    ]
    steps = (await db_session.scalars(select(WorkflowStep))).all()
    for saved in [*(event.details for event in events), *(step.output for step in steps)]:
        assert NOTE.note not in str(saved)


async def test_actions_from_an_old_page_change_nothing(
    db_session: AsyncSession, service: RequestQueueService, patient: PatientProfile
) -> None:
    run = await save_run(db_session, patient, Step.SCHEDULING)

    with pytest.raises(AlreadyChanged):
        await service.escalate(run.care_request_id, NOTE, seen_version=9)
    with pytest.raises(AlreadyChanged):
        await service.return_to_triage(run.care_request_id, seen_version=9)
    with pytest.raises(AlreadyChanged):
        await service.cancel(run.care_request_id, NOTE, seen_version=9)

    assert (run.status, run.cancel_reason) == (RunStatus.ACTIVE, None)


# --- Two people at the same moment ---


@pytest.fixture
async def committed_run(db_engine: AsyncEngine) -> AsyncIterator[WorkflowRun]:
    """Really committed: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        run = make_run(make_care_request(make_profile(make_user("two-staff@example.com"))))
        session.add(run)
        await session.commit()
        yield run
        for model in (AuditEvent, WorkflowStep, WorkflowRun, CareRequest, User):
            await session.execute(delete(model))
        await session.commit()


async def test_only_one_of_two_people_wins(
    db_engine: AsyncEngine, committed_run: WorkflowRun
) -> None:
    request_id = committed_run.care_request_id
    ctx = RequestContext(Actor(committed_run.care_request.submitted_by_user_id, Role.STAFF))
    intents = [Intent.DOCUMENTS, Intent.CANCEL]
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        results = await asyncio.gather(
            *(
                RequestQueueService(db, ctx).triage(
                    request_id, TriageForm(intent=intent, department_id=None), seen_version=1
                )
                for db, intent in zip((one, two), intents, strict=True)
            ),
            return_exceptions=True,
        )

        [winner] = [index for index, result in enumerate(results) if result is None]
        assert isinstance(results[1 - winner], AlreadyChanged)
        # The loser's choice must not have been saved either.
        detail = await RequestQueueService(one, ctx).get(request_id)
        assert detail.intent is intents[winner]
