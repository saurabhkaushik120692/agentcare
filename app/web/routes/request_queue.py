"""Staff pages: the queue of care requests, and what staff do with each one."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import AlreadyChanged, DepartmentUnavailable, InvalidMove
from app.core.permissions import Perm
from app.models import Step
from app.models.care_request import DESCRIPTION_MAX_LENGTH
from app.models.escalation import NOTE_MAX_LENGTH
from app.schemas.care_request import CareRequestForm
from app.schemas.request_queue import NoteForm, TriageForm
from app.services.care_requests import CareRequestService
from app.services.patients import PatientService
from app.services.request_queue import RequestQueueService
from app.web.deps import (
    RowId,
    SignedIn,
    get_care_request_service,
    get_patient_service,
    get_request_queue_service,
    require_perm,
    verify_csrf,
)
from app.web.forms import field_errors
from app.web.templating import render_private
from app.workflow.wording import INTENT_LABELS, STEP_LABELS

router = APIRouter(
    prefix="/requests",
    tags=["request queue"],
    dependencies=[Depends(require_perm(Perm.MANAGE_CARE_REQUESTS))],
)

Queue = Annotated[RequestQueueService, Depends(get_request_queue_service)]
CareRequests = Annotated[CareRequestService, Depends(get_care_request_service)]
Patients = Annotated[PatientService, Depends(get_patient_service)]
FormText = Annotated[str, Form()]
# The version of the run that the page showed, from a hidden field. If it is missing or not
# a number, someone changed the form by hand, and the general error page will do.
Version = Annotated[int, Form()]

# The message to show after a redirect: /requests?done=triaged
DONE_MESSAGES = {
    "submitted": "Request saved.",
    "triaged": "Triage saved.",
    "paused": "Request paused.",
    "cancelled": "Request cancelled. The patient can read the reason.",
    "resumed": "The request is no longer paused.",
    "returned": "Request sent back to triage.",
}

# The later steps get their tab when the part that leads to them is built.
QUEUE_STEPS = (Step.TRIAGE, Step.SCHEDULING, Step.DOCUMENTS)

# The page is shown again with this message, so "reload the page" would be odd advice.
CHANGED = "This request had already changed when you sent this. This is how it looks now."


@router.get("")
async def queue_page(
    request: Request, current: SignedIn, queue: Queue, step: Step = Step.TRIAGE, done: str = ""
) -> Response:
    context = {
        "current": current,
        "queue": await queue.queue(step),
        "step": step,
        "tabs": [(each, STEP_LABELS[each]) for each in QUEUE_STEPS],
        "intent_labels": INTENT_LABELS,
        "notice": DONE_MESSAGES.get(done),
    }
    return render_private(request, "request_queue/list.html", context)


# --- Submit for a patient ---


@router.get("/new/{patient_id}")
async def new_page(
    request: Request, current: SignedIn, patients: Patients, patient_id: RowId
) -> Response:
    context: dict[str, Any] = {
        "current": current,
        "patient": await patients.get(patient_id),
        "max_length": DESCRIPTION_MAX_LENGTH,
        "values": {},
        "errors": {},
    }
    return render_private(request, "request_queue/new.html", context)


@router.post("/new/{patient_id}", dependencies=[Depends(verify_csrf)])
async def submit_for_patient(
    request: Request,
    current: SignedIn,
    patients: Patients,
    care_requests: CareRequests,
    patient_id: RowId,
    description: FormText = "",
) -> Response:
    try:
        form = CareRequestForm(description=description)
    except ValidationError as exc:
        context: dict[str, Any] = {
            "current": current,
            "patient": await patients.get(patient_id),
            "max_length": DESCRIPTION_MAX_LENGTH,
            "values": {"description": description},
            "errors": field_errors(exc),
        }
        return render_private(request, "request_queue/new.html", context, 400)
    request_id = await care_requests.submit_for(patient_id, form)
    return RedirectResponse(f"/requests/{request_id}?done=submitted", status_code=303)


# --- One request ---


@router.get("/{request_id}")
async def detail_page(
    request: Request, current: SignedIn, queue: Queue, request_id: RowId, done: str = ""
) -> Response:
    return await render_detail(request, current, queue, request_id, done=done)


@router.post("/{request_id}/triage", dependencies=[Depends(verify_csrf)])
async def triage(
    request: Request,
    current: SignedIn,
    queue: Queue,
    request_id: RowId,
    version: Version,
    intent: FormText = "",
    department_id: FormText = "",
) -> Response:
    values = {"intent": intent, "department_id": department_id}
    try:
        form = TriageForm.model_validate(values)
        await queue.triage(request_id, form, seen_version=version)
    except (ValidationError, DepartmentUnavailable, AlreadyChanged, InvalidMove) as exc:
        return await render_detail(request, current, queue, request_id, values, exc)
    return RedirectResponse("/requests?done=triaged", status_code=303)


@router.post("/{request_id}/escalate", dependencies=[Depends(verify_csrf)])
async def escalate(
    request: Request,
    current: SignedIn,
    queue: Queue,
    request_id: RowId,
    version: Version,
    concern: FormText = "",
) -> Response:
    try:
        await queue.escalate(request_id, NoteForm(note=concern), seen_version=version)
    except (ValidationError, AlreadyChanged, InvalidMove) as exc:
        values = {"concern": concern}
        return await render_detail(
            request, current, queue, request_id, values, exc, note_field="concern"
        )
    return RedirectResponse("/requests?done=paused", status_code=303)


@router.post("/{request_id}/resume", dependencies=[Depends(verify_csrf)])
async def resume(
    request: Request,
    current: SignedIn,
    queue: Queue,
    request_id: RowId,
    version: Version,
    outcome: FormText = "",
) -> Response:
    try:
        await queue.resume(request_id, NoteForm(note=outcome), seen_version=version)
    except (ValidationError, AlreadyChanged, InvalidMove) as exc:
        values = {"outcome": outcome}
        return await render_detail(
            request, current, queue, request_id, values, exc, note_field="outcome"
        )
    # Back to the request, because whoever resumes it usually goes on with it.
    return RedirectResponse(f"/requests/{request_id}?done=resumed", status_code=303)


@router.post("/{request_id}/return", dependencies=[Depends(verify_csrf)])
async def return_to_triage(
    request: Request, current: SignedIn, queue: Queue, request_id: RowId, version: Version
) -> Response:
    try:
        await queue.return_to_triage(request_id, seen_version=version)
    except (AlreadyChanged, InvalidMove) as exc:
        return await render_detail(request, current, queue, request_id, problem=exc)
    return RedirectResponse(f"/requests/{request_id}?done=returned", status_code=303)


@router.post("/{request_id}/cancel", dependencies=[Depends(verify_csrf)])
async def cancel(
    request: Request,
    current: SignedIn,
    queue: Queue,
    request_id: RowId,
    version: Version,
    reason: FormText = "",
) -> Response:
    try:
        await queue.cancel(request_id, NoteForm(note=reason), seen_version=version)
    except (ValidationError, AlreadyChanged, InvalidMove) as exc:
        values = {"reason": reason}
        return await render_detail(
            request, current, queue, request_id, values, exc, note_field="reason"
        )
    return RedirectResponse("/requests?done=cancelled", status_code=303)


async def render_detail(
    request: Request,
    current: SignedIn,
    queue: RequestQueueService,
    request_id: int,
    values: dict[str, str] | None = None,
    problem: ValidationError | DepartmentUnavailable | AlreadyChanged | InvalidMove | None = None,
    *,
    note_field: str = "note",
    done: str = "",
) -> Response:
    """The page of one request. `problem` is what went wrong with the `values` just sent.

    The page has several forms with a note, and each calls it something else, so that a
    message appears in the right one. `note_field` is the name in the form just sent.
    """
    care_request = await queue.get(request_id)
    error = None
    errors: dict[str, str] = {}
    status_code = 200
    if isinstance(problem, ValidationError):
        errors, status_code = field_errors(problem), 400
        if "note" in errors:
            errors = {note_field: errors["note"]}
    elif isinstance(problem, DepartmentUnavailable):
        errors, status_code = {"department_id": problem.message}, 409
    elif problem is not None:
        error, status_code = CHANGED, 409
    # A request that came back to triage starts with the earlier choices.
    department = care_request.department
    saved_values = {
        "intent": care_request.intent or "",
        "department_id": str(department.id) if department else "",
    }
    context: dict[str, Any] = {
        "current": current,
        "care_request": care_request,
        "departments": await queue.department_choices() if care_request.can_triage else [],
        "intent_labels": INTENT_LABELS,
        # Of two values with the same name, the last one counts: what was just sent.
        "values": {**saved_values, **(values or {})},
        "errors": errors,
        "note_max_length": NOTE_MAX_LENGTH,
        "notice": DONE_MESSAGES.get(done),
        "error": error,
    }
    return render_private(request, "request_queue/detail.html", context, status_code)
