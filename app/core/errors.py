"""Domain exceptions: the errors our own code raises on purpose.

Services, repositories, the workflow and the worker raise these. They know nothing
about HTTP: the web layer decides which status code and page each one gets. That way
a background job or a phase 2 agent tool can catch `NotFound` without any web code.

Every message here may be shown to the user, so it must never contain internal
details (SQL, file paths, other people's data). Put those in the log, or chain the
original exception with `raise ExternalServiceError() from exc`.
"""

from typing import ClassVar


class AppError(Exception):
    """Base class for every expected error in AgentCare.

    Subclasses only change the two class attributes below. Callers can pass a more
    specific, still user-safe, message: `raise NotFound("Appointment not found.")`.
    """

    # A short, stable name for the error kind. JSON clients and tests match on it,
    # so it must not change when we reword the message.
    code: ClassVar[str] = "app_error"
    default_message: ClassVar[str] = "The request could not be completed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class NotFound(AppError):  # noqa: N818 (domain name reads better without "Error")
    """The record does not exist, or the current user may not know that it exists.

    Services also raise this for other users' records (ADR 0004), so a patient
    cannot find out which appointment IDs exist by trying them.
    """

    code = "not_found"
    default_message = "We could not find what you were looking for."


class NotAuthenticated(AppError):  # noqa: N818
    """The action needs a signed-in user and there is none (or the session ended)."""

    code = "not_authenticated"
    default_message = "Please sign in to continue."


class InvalidCredentials(AppError):  # noqa: N818
    """A login attempt failed.

    One message for every reason (unknown email, wrong password, no password set yet,
    deactivated account), so the page never tells an attacker which emails exist.
    The real reason goes to the log only.

    Not a subclass of NotAuthenticated on purpose: that one sends browsers to the
    login page, while this one is shown on the login page itself.
    """

    code = "invalid_credentials"
    default_message = "Email or password is incorrect."


class InvalidLink(AppError):  # noqa: N818
    """An emailed link can't be used: unknown, expired, already used or cancelled.

    One message for every reason, so trying out tokens teaches an attacker nothing.
    """

    code = "invalid_link"
    default_message = "This link is no longer valid."


class WeakPassword(AppError):  # noqa: N818
    """The chosen password breaks our rules. The message says which one."""

    code = "weak_password"
    default_message = "Choose a different password."


class PermissionDenied(AppError):  # noqa: N818
    """The user is signed in but their role may not perform this action."""

    code = "permission_denied"
    default_message = "You do not have permission to do this."


class Conflict(AppError):  # noqa: N818
    """The action clashes with the current state, e.g. the slot was just booked."""

    code = "conflict"
    default_message = "This action conflicts with the current state. Please refresh and try again."


class EmailTaken(Conflict):
    """The email address already belongs to an account.

    Only for staff, who need to know. The public sign-up page never says this.
    """

    code = "email_taken"
    default_message = "This email address already belongs to an account."

    def __init__(self, patient_id: int | None = None) -> None:
        super().__init__()
        # So the page can link to the existing patient. None if the account is not a
        # patient's, or was created a moment ago by someone else.
        self.patient_id = patient_id


class NameTaken(Conflict):
    """Something else already has this name. The message is shown next to the field."""

    code = "name_taken"
    default_message = "This name is already in use."


class DepartmentUnavailable(Conflict):
    """The chosen department does not exist or is inactive, so nothing new can go there."""

    code = "department_unavailable"
    default_message = "This department is not available. Choose another one."


class DoctorUnavailable(Conflict):
    """The doctor or their department is inactive, so they can't be booked."""

    code = "doctor_unavailable"
    default_message = "This doctor or their department is inactive."


class InvalidPeriod(AppError):  # noqa: N818
    """New slots must be in the near future. An older or a very late day is a typing mistake."""

    code = "invalid_period"
    default_message = "Choose days between today and a year from now."


class SlotStarted(Conflict):
    """The time of the slot has come, so it can't be changed any more."""

    code = "slot_started"
    default_message = "This slot has already started."


class AlreadyChanged(Conflict):
    """Someone else changed the record after the user opened the page."""

    code = "already_changed"
    default_message = (
        "Someone else has changed this in the meantime. Reload the page to see the current status."
    )


class InvalidMove(Conflict):
    """The workflow does not allow this move from the state the run is in (ADR 0006)."""

    code = "invalid_move"
    default_message = "This is no longer possible. Reload the page to see the current status."


class TooManyOpenRequests(Conflict):
    """The patient has as many unfinished care requests as we allow."""

    code = "too_many_open_requests"
    default_message = (
        "You have too many open requests. Wait until one is finished, or cancel one you no "
        "longer need."
    )


class ExternalServiceError(AppError):
    """An outside service (email, storage, later the LLM) failed after retries."""

    code = "external_service_error"
    default_message = "A service we depend on is not responding. Please try again later."
