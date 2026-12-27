"""Tests for the words patients see."""

from itertools import product

import pytest

from app.models.workflow_states import Intent, RunStatus, Step
from app.workflow.rules import RunState
from app.workflow.wording import patient_status


def test_every_state_has_words() -> None:
    for step, status, intent in product(Step, RunStatus, [None, *Intent]):
        assert patient_status(RunState(step, status), intent)


@pytest.mark.parametrize(
    ("intent", "text"),
    [
        (Intent.BOOK, "Waiting for an appointment"),
        (Intent.RESCHEDULE, "Waiting for a new appointment time"),
        (Intent.CANCEL, "Your appointment is being cancelled"),
    ],
)
def test_scheduling_depends_on_the_intent(intent: Intent, text: str) -> None:
    assert patient_status(RunState(Step.SCHEDULING, RunStatus.ACTIVE), intent) == text
    # The status comes first, whatever the intent.
    assert patient_status(RunState(Step.SCHEDULING, RunStatus.CANCELLED), intent) == "Cancelled"
