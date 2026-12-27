"""The words that pages use for steps, statuses and intents.

Patients should not have to know what "triage" or "escalated" means, so they get their own
words. Staff see the real step.
"""

from app.models.workflow_states import Intent, RunStatus, Step
from app.workflow.rules import RunState

# Shown whatever the step is. "active" is missing: then the step says what is going on.
_BY_STATUS = {
    RunStatus.WAITING_ON_PATIENT: "Waiting for you",
    RunStatus.ESCALATED: "Being checked by our staff",
    RunStatus.COMPLETED: "Finished",
    RunStatus.CANCELLED: "Cancelled",
    RunStatus.FAILED: "Something went wrong. Please contact us.",
}

_BY_STEP = {
    Step.TRIAGE: "Received",
    Step.SCHEDULING: "Waiting for an appointment",
    Step.DOCUMENTS: "Checking your documents",
    Step.CONFIRMATION: "Being confirmed",
    Step.FOLLOW_UP: "Confirmed",
}

# "Waiting for an appointment" would confuse someone who asked to cancel theirs.
_SCHEDULING_BY_INTENT = {
    Intent.RESCHEDULE: "Waiting for a new appointment time",
    Intent.CANCEL: "Your appointment is being cancelled",
}


def patient_status(state: RunState, intent: Intent | None) -> str:
    if state.status is not RunStatus.ACTIVE:
        return _BY_STATUS[state.status]
    if state.step is Step.SCHEDULING and intent is not None:
        return _SCHEDULING_BY_INTENT.get(intent, _BY_STEP[Step.SCHEDULING])
    return _BY_STEP[state.step]


# --- For staff ---

INTENT_LABELS = {
    Intent.BOOK: "A new appointment",
    Intent.RESCHEDULE: "Another time for an appointment",
    Intent.CANCEL: "To cancel an appointment",
    Intent.DOCUMENTS: "Help with documents",
}

STEP_LABELS = {
    Step.TRIAGE: "Triage",
    Step.SCHEDULING: "Ready for scheduling",
    Step.DOCUMENTS: "Documents",
    Step.CONFIRMATION: "Confirmation",
    Step.FOLLOW_UP: "Follow-up",
}

_STAFF_STATUS = {
    RunStatus.ACTIVE: "",
    RunStatus.WAITING_ON_PATIENT: "waiting for the patient",
    RunStatus.ESCALATED: "paused",
    RunStatus.COMPLETED: "finished",
    RunStatus.CANCELLED: "cancelled",
    RunStatus.FAILED: "failed",
}


def staff_status(state: RunState) -> str:
    """The step, and the status unless it is the normal one: "Triage, paused"."""
    step, status = STEP_LABELS[state.step], _STAFF_STATUS[state.status]
    return f"{step}, {status}" if status else step
