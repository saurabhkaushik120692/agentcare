"""Tests for the state machine's rules. No database: they run in milliseconds.

The rules were written after these tests. ALLOWED is the table from the design, typed in
by hand. It must not be computed from the rules, or a mistake in them would be in both.
"""

from itertools import product

import pytest

from app.core.errors import InvalidMove
from app.models.workflow_states import Intent, Move, RunStatus, Step
from app.workflow.rules import WORKFLOW_PLANS, RunState, next_state

ACTIVE = RunStatus.ACTIVE
WAITING = RunStatus.WAITING_ON_PATIENT
ESCALATED = RunStatus.ESCALATED
COMPLETED = RunStatus.COMPLETED
CANCELLED = RunStatus.CANCELLED

# Every move that is allowed for a booking: (step, status, move) -> (step, status).
ALLOWED = {
    # Completing a step leads to the next one, and the last one ends the run.
    (Step.TRIAGE, ACTIVE, Move.COMPLETE_STEP): (Step.SCHEDULING, ACTIVE),
    (Step.SCHEDULING, ACTIVE, Move.COMPLETE_STEP): (Step.DOCUMENTS, ACTIVE),
    (Step.DOCUMENTS, ACTIVE, Move.COMPLETE_STEP): (Step.CONFIRMATION, ACTIVE),
    (Step.CONFIRMATION, ACTIVE, Move.COMPLETE_STEP): (Step.FOLLOW_UP, ACTIVE),
    (Step.FOLLOW_UP, ACTIVE, Move.COMPLETE_STEP): (Step.FOLLOW_UP, COMPLETED),
    # A wrong triage can be corrected until the appointment is confirmed.
    (Step.SCHEDULING, ACTIVE, Move.RETURN_TO_TRIAGE): (Step.TRIAGE, ACTIVE),
    (Step.DOCUMENTS, ACTIVE, Move.RETURN_TO_TRIAGE): (Step.TRIAGE, ACTIVE),
}
for _step in Step:
    ALLOWED.update(
        {
            # Escalating pauses the step, and resuming continues it.
            (_step, ACTIVE, Move.ESCALATE): (_step, ESCALATED),
            (_step, ESCALATED, Move.RESUME): (_step, ACTIVE),
            # Any run that is not over can be cancelled.
            (_step, ACTIVE, Move.CANCEL): (_step, CANCELLED),
            (_step, WAITING, Move.CANCEL): (_step, CANCELLED),
            (_step, ESCALATED, Move.CANCEL): (_step, CANCELLED),
        }
    )

EVERYTHING = list(product(Step, RunStatus, Move))  # 5 steps x 6 statuses x 6 moves = 180


@pytest.mark.parametrize(("step", "status", "move"), EVERYTHING)
def test_every_move_from_every_state(step: Step, status: RunStatus, move: Move) -> None:
    state = RunState(step, status)
    expected = ALLOWED.get((step, status, move))

    if expected is None:
        with pytest.raises(InvalidMove):
            next_state(state, move, Intent.BOOK)
    else:
        assert next_state(state, move, Intent.BOOK) == RunState(*expected)


def test_a_new_run_starts_at_triage() -> None:
    assert next_state(None, Move.SUBMIT) == RunState(Step.TRIAGE, ACTIVE)


@pytest.mark.parametrize("move", [move for move in Move if move is not Move.SUBMIT])
def test_a_new_run_can_only_be_submitted(move: Move) -> None:
    with pytest.raises(InvalidMove):
        next_state(None, move, Intent.BOOK)


@pytest.mark.parametrize(
    ("intent", "steps"),
    [
        (
            Intent.BOOK,
            [Step.TRIAGE, Step.SCHEDULING, Step.DOCUMENTS, Step.CONFIRMATION, Step.FOLLOW_UP],
        ),
        (Intent.RESCHEDULE, [Step.TRIAGE, Step.SCHEDULING, Step.CONFIRMATION]),
        (Intent.CANCEL, [Step.TRIAGE, Step.SCHEDULING, Step.CONFIRMATION]),
        (Intent.DOCUMENTS, [Step.TRIAGE, Step.DOCUMENTS, Step.CONFIRMATION]),
    ],
)
def test_each_intent_goes_through_its_own_steps(intent: Intent, steps: list[Step]) -> None:
    state = next_state(None, Move.SUBMIT)
    visited = [state.step]
    while state.status is ACTIVE:
        state = next_state(state, Move.COMPLETE_STEP, intent)
        if state.status is ACTIVE:
            visited.append(state.step)

    assert visited == steps
    assert state == RunState(steps[-1], COMPLETED)


def test_every_intent_has_a_plan() -> None:
    assert set(WORKFLOW_PLANS) == set(Intent)


def test_only_completing_a_step_needs_the_intent() -> None:
    triage = RunState(Step.TRIAGE, ACTIVE)

    # Not known yet at triage, and a patient may cancel before anyone has looked.
    assert next_state(triage, Move.CANCEL).status is CANCELLED
    assert next_state(triage, Move.ESCALATE).status is ESCALATED
    # A bug in our code, not something a user did, so not an InvalidMove.
    with pytest.raises(ValueError, match="intent"):
        next_state(triage, Move.COMPLETE_STEP)


def test_a_step_outside_the_plan_is_a_bug() -> None:
    # Sending documents involves no scheduling.
    with pytest.raises(ValueError, match="scheduling"):
        next_state(RunState(Step.SCHEDULING, ACTIVE), Move.COMPLETE_STEP, Intent.DOCUMENTS)
