"""Tests for the words patients see."""

from itertools import product

import pytest

from app.models.workflow_states import Intent, RunStatus, Step
from app.workflow.rules import RunState
from app.workflow.wording import INTENT_LABELS, patient_status, staff_status


def test_every_state_has_words() -> None:
    for step, status, intent in product(Step, RunStatus, [None, *Intent]):
        assert patient_status(RunState(step, status), intent)
        assert staff_status(RunState(step, status))
    assert set(INTENT_LABELS) == set(Intent)


def test_staff_see_the_real_step() -> None:
    assert staff_status(RunState(Step.SCHEDULING, RunStatus.ACTIVE)) == "Ready for scheduling"
    assert staff_status(RunState(Step.TRIAGE, RunStatus.ESCALATED)) == "Triage, paused"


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
