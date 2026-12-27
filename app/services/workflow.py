"""Moving a care request through its workflow: the only code that changes a run (ADR 0006).

    from app.services import workflow
    await workflow.transition(self.db, self.ctx, run, Move.CANCEL, seen_version=None)
    await self.db.commit()

app/workflow/rules.py decides whether a move is allowed. This module saves it: the run,
its history and the audit event, all in the caller's transaction. Like audit.record(),
these functions never commit, so the caller's own changes are saved together with the
move or not at all. They don't check permissions either; the calling service does.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.context import RequestContext
from app.core.errors import AlreadyChanged
from app.models import AuditAction, CareRequest, Move, Step, WorkflowRun, WorkflowStep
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
) -> None:
    """Make a move, or raise InvalidMove or AlreadyChanged and change nothing.

    `run.care_request` must be loaded. Completing a step reads its intent, so when triage
    is completed, set the intent on the request first.

    `seen_version` is the run's version when the user opened the page, sent back by the
    form. Pass None only if it doesn't matter what has happened since, as when patients
    cancel. It has no default, so that nobody leaves it out by accident.

    `output` is what was decided: ids and choices only, never the patient's words.
    """
    # Someone may have opened the page ten minutes ago, and the run has changed since.
    if seen_version is not None and seen_version != run.version:
        raise AlreadyChanged()

    old_step = run.current_step
    new = next_state(RunState(old_step, run.status), move, run.care_request.intent)
    run.current_step = new.step
    run.status = new.status
    try:
        await db.flush()  # UPDATE now, so that a clash shows up here
    except StaleDataError as exc:
        # Someone saved a change in the moment since we read the run. See the version
        # counter in app/models/workflow_run.py.
        await db.rollback()
        raise AlreadyChanged() from exc
    _record(db, ctx, run, move, old_step, output or {})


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
