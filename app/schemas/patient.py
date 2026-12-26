"""What the patient service hands back to the web layer."""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.models import EmailStatus


class AccountStatus(StrEnum):
    """Can this patient sign in? Worked out from the user row, never stored."""

    NOT_ACTIVATED = "not_activated"  # no password yet
    ACTIVE = "active"
    DEACTIVATED = "deactivated"


class PatientSummary(BaseModel):
    """One line in the search results."""

    model_config = ConfigDict(frozen=True)

    id: int  # patient_profiles.id, the id in the address of the patient's page
    full_name: str
    email: str
    phone: str | None
    date_of_birth: date
    status: AccountStatus


class PatientSearchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    patients: list[PatientSummary]
    # There are more matches than we return, so staff should type more.
    has_more: bool


class ActivationEmail(BaseModel):
    """How the latest activation email is doing."""

    model_config = ConfigDict(frozen=True)

    status: EmailStatus
    # Still pending, but a try has failed already. The worker will try again.
    has_failed_before: bool
    requested_at: datetime
    sent_at: datetime | None


class PatientDetail(PatientSummary):
    """The patient's page: everything in the summary, and more."""

    registered_by_staff: bool
    # None if the patient needs no link any more, or was never sent one.
    activation_email: ActivationEmail | None
