"""What a patient writes to ask for care, and what they see of it afterwards."""

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.models.care_request import DESCRIPTION_MAX_LENGTH
from app.schemas.text import tidy_text

DESCRIPTION_MIN_LENGTH = 10


def _tidy_description(value: str) -> str:
    text = tidy_text(value, "The text")
    if len(text) < DESCRIPTION_MIN_LENGTH:
        raise ValueError("Tell us a little more, so that we can help you.")
    if len(text) > DESCRIPTION_MAX_LENGTH:
        raise ValueError(f"Use at most {DESCRIPTION_MAX_LENGTH} characters.")
    return text


class CareRequestForm(BaseModel):
    model_config = ConfigDict(frozen=True)

    # The lengths are checked in the validator, after tidying, so there is no Field() here.
    description: Annotated[str, AfterValidator(_tidy_description)]


class MyRequest(BaseModel):
    """One line in the patient's own list."""

    model_config = ConfigDict(frozen=True)

    id: int
    description: str
    created_at: datetime
    # In plain words: see app/workflow/wording.py.
    status_text: str


class MyRequestDetail(MyRequest):
    """The page of one request."""

    department_name: str | None
    # Not over yet, so it can be cancelled.
    is_open: bool
    # The emergency check found something, and nobody has looked at it yet.
    is_emergency: bool
    # Our staff wrote it down for the patient.
    by_staff: bool
    # Why our staff cancelled it. None if it is not cancelled, or the patient did it.
    cancel_reason: str | None
