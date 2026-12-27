"""Moving a care request through its workflow: the only code that changes a run (ADR 0006).

    from app.services import workflow
    await workflow.transition(self.db, self.ctx, run, Move.CANCEL, seen_version=None)
    await self.db.commit()

app/workflow/rules.py decides whether a move is allowed. This module saves it: the run,
its history and the audit event, all in the caller's transaction. Like audit.record(),
these functions never commit, so the caller's own changes are saved together with the
move or not at all. They don't check permissions either; the calling service does.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.context import RequestContext
from app.core.errors import AlreadyChanged
from app.models import (
    AuditAction,
    CareRequest,
    Escalation,
    EscalationReason,
    Move,
    RunStatus,
    Step,
    WorkflowRun,
    WorkflowStep,
)
from app.repositories import EscalationRepository
from app.services import audit
from app.workflow.rules import RunState, next_state

AUDIT_ACTIONS: dict[Move, AuditAction] = {
    Move.SUBMIT: AuditAction.REQUEST_SUBMITTED,
    Move.COMPLETE_STEP: AuditAction.REQUEST_STEP_COMPLETED,
    Move.ESCALATE: AuditAction.REQUEST_ESCALATED,
    Move.RESUME: AuditAction.REQUEST_RESUMED,
    Move.RETURN_TO_TRIAGE: AuditAction.REQUEST_RETURNED_TO_TRIAGE,
    Move.CANCEL: AuditAction.REQUEST_CANCELLED,
}


async def start_run(
    db: AsyncSession, ctx: RequestContext, care_request: CareRequest
) -> WorkflowRun:
    """Create the run of a new request. This is the move "submit"."""
    state = next_state(None, Move.SUBMIT)
    run = WorkflowRun(care_request=care_request, current_step=state.step, status=state.status)
    db.add(run)
    await db.flush()  # INSERT now: the history and the audit event need the ids
    _record(db, ctx, run, Move.SUBMIT, state.step, {})
    return run


async def transition(
    db: AsyncSession,
    ctx: RequestContext,
    run: WorkflowRun,
    move: Move,
    *,
    seen_version: int | None,
    output: dict[str, Any] | None = None,
    note: str | None = None,
) -> None:
    """Make a move, or raise InvalidMove or AlreadyChanged and change nothing.

    `run.care_request` must be loaded. Completing a step reads its intent, so when triage
    is completed, set the intent on the request first.

    `seen_version` is the run's version when the user opened the page, sent back by the
    form. Pass None only if it doesn't matter what has happened since, as when patients
    cancel. It has no default, so that nobody leaves it out by accident.

    `output` is what was decided: ids and choices only, never the patient's words.

    `note` is what staff wrote about it: why they cancel, which the patient reads, or what
    they found out before they resume.

    An escalated run always has exactly one open row in `escalations`. So escalating goes
    through escalate(), which adds it, and any move that ends the pause resolves it here.
    """
    if move is Move.ESCALATE:
        raise ValueError("use escalate(), which also records the reason")
    if note is not None and move not in (Move.RESUME, Move.CANCEL):
        raise ValueError(f"a note with {move} would be lost: it is stored nowhere")
    await _make_move(db, ctx, run, move, seen_version, output or {}, note)


async def escalate(
    db: AsyncSession,
    ctx: RequestContext,
    run: WorkflowRun,
    reason: EscalationReason,
    *,
    seen_version: int | None,
    note: str | None = None,
) -> None:
    """Pause the run until someone has looked at it. Otherwise like transition()."""
    await _make_move(db, ctx, run, Move.ESCALATE, seen_version, {"reason": reason})
    db.add(Escalation(run_id=run.id, reason=reason, note=note))


async def _make_move(
    db: AsyncSession,
    ctx: RequestContext,
    run: WorkflowRun,
    move: Move,
    seen_version: int | None,
    output: dict[str, Any],
    note: str | None = None,
) -> None:
    # Someone may have opened the page ten minutes ago, and the run has changed since.
    if seen_version is not None and seen_version != run.version:
        raise AlreadyChanged()

    old = RunState(run.current_step, run.status)
    new = next_state(old, move, run.care_request.intent)
    run.current_step = new.step
    run.status = new.status
    if move is Move.CANCEL:
        run.cancel_reason = note
    try:
        await db.flush()  # UPDATE now, so that a clash shows up here
    except StaleDataError as exc:
        # Someone saved a change in the moment since we read the run. See the version
        # counter in app/models/workflow_run.py.
        await db.rollback()
        raise AlreadyChanged() from exc
    if old.status is RunStatus.ESCALATED:
        await _resolve_escalation(db, ctx, run, note)
    _record(db, ctx, run, move, old.step, output)


async def _resolve_escalation(
    db: AsyncSession, ctx: RequestContext, run: WorkflowRun, note: str | None
) -> None:
    """Close the open escalation. Every move out of "escalated" ends up here."""
    escalation = await EscalationRepository(db).get_open(run.id)
    if escalation is None or ctx.actor is None:
        # Both are bugs: escalate() always adds the row, and only a person may resolve it.
        raise ValueError("an escalation can only be resolved once, and by a person")
    escalation.resolved_at = datetime.now(UTC)
    escalation.resolved_by_user_id = ctx.actor.user_id
    escalation.resolution_note = note


def _record(
    db: AsyncSession,
    ctx: RequestContext,
    run: WorkflowRun,
    move: Move,
    step: Step,
    output: dict[str, Any],
) -> None:
    """Add the history row and the audit event. `step` is where the move was made."""
    db.add(
        WorkflowStep(
            run_id=run.id,
            step=step,
            move=move,
            actor_user_id=ctx.actor.user_id if ctx.actor else None,
            output=output,
        )
    )
    # About the request, not the run: "what happened to this request?" is what people ask.
    details = {"run_id": run.id, "step": step}
    audit.record(db, ctx, AUDIT_ACTIONS[move], run.care_request, details)
