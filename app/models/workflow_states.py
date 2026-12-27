"""The words that describe a care request's progress (ADR 0006).

They are kept apart from the tables because the rules in app/workflow/rules.py use them
too. The rules can then be read and tested without thinking about the database.
"""

from enum import StrEnum


class Intent(StrEnum):
    """What the patient wants. Chosen at triage; it decides which steps follow."""

    BOOK = "book"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    DOCUMENTS = "documents"


class Step(StrEnum):
    """Where in the process a request is."""

    TRIAGE = "triage"
    SCHEDULING = "scheduling"
    DOCUMENTS = "documents"
    CONFIRMATION = "confirmation"
    FOLLOW_UP = "follow_up"


class RunStatus(StrEnum):
    """How the work on the current step is going."""

    ACTIVE = "active"
    WAITING_ON_PATIENT = "waiting_on_patient"
    ESCALATED = "escalated"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


# The work is over, and nothing can change the run any more.
FINAL_STATUSES = frozenset({RunStatus.COMPLETED, RunStatus.CANCELLED, RunStatus.FAILED})


class Move(StrEnum):
    """What someone does to a run. Each one is allowed only in certain states."""

    SUBMIT = "submit"
    COMPLETE_STEP = "complete_step"
    ESCALATE = "escalate"
    RESUME = "resume"
    RETURN_TO_TRIAGE = "return_to_triage"
    CANCEL = "cancel"
