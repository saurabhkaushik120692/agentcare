"""Tests for saving workflow moves. Which moves are allowed is in tests/workflow."""

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import joinedload

from app.core.context import Actor, RequestContext
from app.core.errors import AlreadyChanged, InvalidMove
from app.db.engine import make_session_factory
from app.models import (
    AuditAction,
    AuditEvent,
    CareRequest,
    Escalation,
    EscalationReason,
    Intent,
    Move,
    Role,
    RunStatus,
    Step,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.services import workflow
from tests.support.factories import make_care_request, make_profile, make_run, make_user

pytestmark = pytest.mark.anyio

CONCERN = EscalationReason.STAFF_CONCERN


@pytest.fixture
async def care_request(db_session: AsyncSession) -> CareRequest:
    care_request = make_care_request(make_profile(make_user()))
    db_session.add(care_request)
    await db_session.commit()
    return care_request


@pytest.fixture
def ctx(care_request: CareRequest) -> RequestContext:
    return RequestContext(Actor(care_request.submitted_by_user_id, Role.STAFF), "request-1")


@pytest.fixture
async def run(
    db_session: AsyncSession, ctx: RequestContext, care_request: CareRequest
) -> WorkflowRun:
    run = await workflow.start_run(db_session, ctx, care_request)
    await db_session.commit()
    return run


async def history(db: AsyncSession) -> Sequence[WorkflowStep]:
    return (await db.scalars(select(WorkflowStep).order_by(WorkflowStep.id))).all()


async def events(db: AsyncSession) -> Sequence[AuditEvent]:
    return (await db.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()


def test_every_move_has_an_audit_action() -> None:
    assert set(workflow.AUDIT_ACTIONS) == set(Move)


async def test_start_run(db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext) -> None:
    assert ctx.actor is not None
    assert (run.current_step, run.status) == (Step.TRIAGE, RunStatus.ACTIVE)

    [step] = await history(db_session)
    assert (step.run_id, step.step, step.move) == (run.id, Step.TRIAGE, Move.SUBMIT)
    assert step.actor_user_id == ctx.actor.user_id

    [event] = await events(db_session)
    assert event.action == AuditAction.REQUEST_SUBMITTED
    assert (event.entity_type, event.entity_id) == ("care_requests", run.care_request_id)
    assert event.details == {"run_id": run.id, "step": "triage"}


async def test_a_move_saves_the_run_its_history_and_the_audit_event(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    run.care_request.intent = Intent.DOCUMENTS
    await workflow.transition(
        db_session,
        ctx,
        run,
        Move.COMPLETE_STEP,
        seen_version=1,
        output={"intent": Intent.DOCUMENTS},
    )
    await db_session.commit()

    # The plan for documents skips scheduling.
    assert (run.current_step, run.status) == (Step.DOCUMENTS, RunStatus.ACTIVE)
    assert run.version == 2
    step = (await history(db_session))[-1]
    assert (step.step, step.move) == (Step.TRIAGE, Move.COMPLETE_STEP)
    assert step.output == {"intent": "documents"}
    assert (await events(db_session))[-1].action == AuditAction.REQUEST_STEP_COMPLETED


async def test_the_app_itself_can_make_a_move(db_session: AsyncSession, run: WorkflowRun) -> None:
    await workflow.escalate(
        db_session,
        RequestContext(None),
        run,
        EscalationReason.EMERGENCY_PHRASE,
        seen_version=None,
    )
    await db_session.commit()

    assert run.status is RunStatus.ESCALATED
    assert (await history(db_session))[-1].actor_user_id is None
    assert (await events(db_session))[-1].actor_user_id is None


async def test_a_move_that_is_not_allowed_changes_nothing(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    with pytest.raises(InvalidMove):
        await workflow.transition(db_session, ctx, run, Move.RESUME, seen_version=1)
    await db_session.commit()

    assert (run.status, run.version) == (RunStatus.ACTIVE, 1)
    assert len(await history(db_session)) == 1  # only the submit
    assert len(await events(db_session)) == 1


async def test_a_page_opened_before_the_last_change_is_refused(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    await workflow.escalate(db_session, ctx, run, CONCERN, seen_version=1)
    await workflow.transition(db_session, ctx, run, Move.RESUME, seen_version=2)
    await db_session.commit()

    # The run is active at triage again, so the rules would allow this move. But whoever
    # opened the page at version 1 does not know about the escalation.
    with pytest.raises(AlreadyChanged):
        await workflow.escalate(db_session, ctx, run, CONCERN, seen_version=1)
    # Without a version it does not matter.
    await workflow.transition(db_session, ctx, run, Move.CANCEL, seen_version=None)
    assert run.status is RunStatus.CANCELLED


@pytest.mark.parametrize("move", [Move.RESUME, Move.CANCEL])
async def test_ending_the_pause_resolves_the_escalation(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext, move: Move
) -> None:
    assert ctx.actor is not None
    await workflow.escalate(db_session, ctx, run, CONCERN, seen_version=1, note="Please check")
    await db_session.commit()
    escalation = (await db_session.scalars(select(Escalation))).one()
    assert (escalation.run_id, escalation.note) == (run.id, "Please check")
    assert escalation.resolved_at is None

    await workflow.transition(db_session, ctx, run, move, seen_version=2, note="Checked")
    await db_session.commit()

    assert escalation.resolution_note == "Checked"
    assert run.cancel_reason == ("Checked" if move is Move.CANCEL else None)
    assert escalation.resolved_at is not None
    assert escalation.resolved_by_user_id == ctx.actor.user_id


async def test_escalations_need_a_reason_and_a_person_to_resolve_them(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    with pytest.raises(ValueError, match="use escalate"):
        await workflow.transition(db_session, ctx, run, Move.ESCALATE, seen_version=1)

    await workflow.escalate(db_session, ctx, run, CONCERN, seen_version=1)
    with pytest.raises(ValueError, match="by a person"):
        await workflow.transition(
            db_session, RequestContext(None), run, Move.RESUME, seen_version=2
        )


async def test_a_note_is_never_silently_lost(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    with pytest.raises(ValueError, match="stored nowhere"):
        await workflow.transition(
            db_session, ctx, run, Move.COMPLETE_STEP, seen_version=1, note="Hello"
        )


async def test_nothing_is_saved_until_the_caller_commits(
    db_session: AsyncSession, run: WorkflowRun, ctx: RequestContext
) -> None:
    await workflow.transition(db_session, ctx, run, Move.CANCEL, seen_version=1)
    await db_session.rollback()

    await db_session.refresh(run)
    assert run.status is RunStatus.ACTIVE
    assert len(await history(db_session)) == 1
    assert len(await events(db_session)) == 1


# --- Two people at the same moment ---


@pytest.fixture
async def committed_run_id(db_engine: AsyncEngine) -> AsyncIterator[int]:
    """A really committed run: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        run = make_run(make_care_request(make_profile(make_user("two-people@example.com"))))
        session.add(run)
        await session.commit()
        yield run.id
        for model in (AuditEvent, Escalation, WorkflowStep, WorkflowRun, CareRequest, User):
            await session.execute(delete(model))
        await session.commit()


async def load(db: AsyncSession, run_id: int) -> WorkflowRun:
    query = (
        select(WorkflowRun)
        .options(joinedload(WorkflowRun.care_request))
        .where(WorkflowRun.id == run_id)
    )
    return (await db.scalars(query)).one()


async def test_two_moves_at_the_same_moment(db_engine: AsyncEngine, committed_run_id: int) -> None:
    ctx = RequestContext(None)
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        # Both read version 1, so for both the page is up to date and the move is allowed.
        first = await load(one, committed_run_id)
        second = await load(two, committed_run_id)

        await workflow.escalate(one, ctx, first, CONCERN, seen_version=1)
        # The second UPDATE waits until the first transaction ends...
        task = asyncio.create_task(
            workflow.transition(two, ctx, second, Move.CANCEL, seen_version=1)
        )
        await asyncio.sleep(0.2)
        assert not task.done()
        await one.commit()

        # ...and then finds no row with version 1 any more.
        with pytest.raises(AlreadyChanged):
            await task

        assert (await load(two, committed_run_id)).status is RunStatus.ESCALATED
        assert [step.move for step in await history(two)] == [Move.ESCALATE]
