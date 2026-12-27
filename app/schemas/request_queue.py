"""What staff see of care requests, and what they decide in triage."""

from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
)

from app.models import EscalationReason, Intent, Step
from app.schemas.department import DepartmentView
from app.schemas.patient import PatientSummary


def _require_intent(value: object) -> object:
    # The list's "Choose..." option sends an empty text.
    if value == "":
        raise ValueError("Choose what the patient needs.")
    return value


def _empty_to_none(value: object) -> object:
    return None if value == "" else value


def _booking_needs_department(value: int | None, info: ValidationInfo) -> int | None:
    # info.data holds the fields above this one that were valid, so `intent` must come first
    # in the class. If it was wrong it is missing here, and has its own message already.
    if value is None and info.data.get("intent") is Intent.BOOK:
        raise ValueError("Choose the department to book with.")
    return value


class TriageForm(BaseModel):
    model_config = ConfigDict(frozen=True)

    intent: Annotated[Intent, BeforeValidator(_require_intent)]
    # The limits are those of an id: see RowId in app/web/deps.py.
    department_id: Annotated[
        int | None,
        Field(ge=1, le=2**63 - 1),
        BeforeValidator(_empty_to_none),
        AfterValidator(_booking_needs_department),
    ]


class QueueItem(BaseModel):
    """One line in the queue."""

    model_config = ConfigDict(frozen=True)

    id: int  # care_requests.id, the id in the address of the request's page
    patient_name: str
    description: str
    created_at: datetime
    # Both are None until triage.
    intent: Intent | None
    department_name: str | None
    # Why it is paused. None for a request that is not.
    escalation_reason: EscalationReason | None = None


class QueueList(BaseModel):
    """The requests that are first in line, and how many there are in total."""

    model_config = ConfigDict(frozen=True)

    items: list[QueueItem]
    total: int


class RequestQueue(BaseModel):
    """The queue page."""

    model_config = ConfigDict(frozen=True)

    # Paused requests, whatever their step. Shown on top, whichever step is open.
    escalated: QueueList
    # The requests waiting at the chosen step.
    waiting: QueueList
    # How many are waiting at each step, for the tabs.
    counts: dict[Step, int]


class RequestDetail(BaseModel):
    """The page of one request."""

    model_config = ConfigDict(frozen=True)

    id: int
    # The run's version. The form sends it back, so that transition() can tell whether
    # someone else changed the run after this page was opened.
    version: int
    patient: PatientSummary
    description: str
    created_at: datetime
    status_text: str
    intent: Intent | None
    department: DepartmentView | None
    can_triage: bool
    # Why it is paused, and what staff wrote about that. None if it is not.
    escalation_reason: EscalationReason | None
    escalation_note: str | None
