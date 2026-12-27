"""The state machine's rules: which moves are allowed, and where they lead (ADR 0006).

next_state() only decides. It changes nothing and does not know that a database exists.
That makes it a "pure function": the same input always gives the same answer, so every
combination can be tested in milliseconds. Saving the result is transition()'s job.
"""

from dataclasses import dataclass
from typing import assert_never

from app.core.errors import InvalidMove
from app.models.workflow_states import FINAL_STATUSES, Intent, Move, RunStatus, Step

# The steps each kind of request goes through, in order.
WORKFLOW_PLANS: dict[Intent, tuple[Step, ...]] = {
    Intent.BOOK: (
        Step.TRIAGE,
        Step.SCHEDULING,
        Step.DOCUMENTS,
        Step.CONFIRMATION,
        Step.FOLLOW_UP,
    ),
    Intent.RESCHEDULE: (Step.TRIAGE, Step.SCHEDULING, Step.CONFIRMATION),
    Intent.CANCEL: (Step.TRIAGE, Step.SCHEDULING, Step.CONFIRMATION),
    Intent.DOCUMENTS: (Step.TRIAGE, Step.DOCUMENTS, Step.CONFIRMATION),
}

# From here a wrong triage can still be corrected. Later the patient has already been told
# about the appointment, so it has to be cancelled instead.
RETURNABLE_STEPS = frozenset({Step.SCHEDULING, Step.DOCUMENTS})


@dataclass(frozen=True, slots=True)
class RunState:
    """Where a run is: the two fields that the rules are about.

    Frozen, so next_state() can't change the one it is given. It returns a new one.
    """

    step: Step
    status: RunStatus


def next_state(state: RunState | None, move: Move, intent: Intent | None = None) -> RunState:
    """Return the state that `move` leads to, or raise InvalidMove if it is not allowed.

    `state` is None for a run that does not exist yet. `intent` is only needed to complete
    a step, because it decides which step comes next.
    """
    if state is None:
        _allow_if(move is Move.SUBMIT)
        return RunState(Step.TRIAGE, RunStatus.ACTIVE)

    match move:
        case Move.SUBMIT:
            raise InvalidMove()  # submitted already
        case Move.COMPLETE_STEP:
            _allow_if(state.status is RunStatus.ACTIVE)
            return _after(state.step, intent)
        case Move.ESCALATE:
            _allow_if(state.status is RunStatus.ACTIVE)
            return RunState(state.step, RunStatus.ESCALATED)
        case Move.RESUME:
            _allow_if(state.status is RunStatus.ESCALATED)
            return RunState(state.step, RunStatus.ACTIVE)
        case Move.RETURN_TO_TRIAGE:
            _allow_if(state.status is RunStatus.ACTIVE and state.step in RETURNABLE_STEPS)
            return RunState(Step.TRIAGE, RunStatus.ACTIVE)
        case Move.CANCEL:
            _allow_if(state.status not in FINAL_STATUSES)
            return RunState(state.step, RunStatus.CANCELLED)
        case _:
            # Never runs. It makes Pyright report an error here if someone adds a Move and
            # forgets to handle it above.
            assert_never(move)


def _allow_if(allowed: bool) -> None:
    if not allowed:
        raise InvalidMove()


def _after(step: Step, intent: Intent | None) -> RunState:
    """The state after completing `step`: the next step in the plan, or the end."""
    # These two are bugs in our own code, never something a user did. ValueError becomes a
    # 500 page and a traceback in the log, instead of a polite message that hides the bug.
    if intent is None:
        raise ValueError("completing a step needs the intent")
    plan = WORKFLOW_PLANS[intent]
    if step not in plan:
        raise ValueError(f"the plan for {intent} has no step {step}")

    position = plan.index(step)
    if position == len(plan) - 1:
        return RunState(step, RunStatus.COMPLETED)
    return RunState(plan[position + 1], RunStatus.ACTIVE)


def is_allowed(state: RunState, move: Move) -> bool:
    """Whether to offer `move` on a page. It asks the rules, so the two can't disagree.

    Not for "complete step", which needs the intent and has its own form at every step.
    """
    try:
        next_state(state, move)
    except InvalidMove:
        return False
    return True
