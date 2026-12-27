"""Staff pages: the queue of care requests, and triage."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import AlreadyChanged, DepartmentUnavailable, InvalidMove
from app.core.permissions import Perm
from app.models import Step
from app.schemas.request_queue import TriageForm
from app.services.request_queue import RequestQueueService
from app.web.deps import RowId, SignedIn, get_request_queue_service, require_perm, verify_csrf
from app.web.forms import field_errors
from app.web.templating import render_private
from app.workflow.wording import INTENT_LABELS, STEP_LABELS

router = APIRouter(
    prefix="/requests",
    tags=["request queue"],
    dependencies=[Depends(require_perm(Perm.MANAGE_CARE_REQUESTS))],
)

Queue = Annotated[RequestQueueService, Depends(get_request_queue_service)]
FormText = Annotated[str, Form()]

# The message to show after a redirect: /requests?done=triaged
DONE_MESSAGES = {"triaged": "Triage saved."}

# The later steps get their tab when the part that leads to them is built.
QUEUE_STEPS = (Step.TRIAGE, Step.SCHEDULING, Step.DOCUMENTS)

# The page is shown again with this message, so "reload the page" would be odd advice.
CHANGED = "Someone else has changed this request in the meantime. This is how it looks now."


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


@router.get("/{request_id}")
async def detail_page(
    request: Request, current: SignedIn, queue: Queue, request_id: RowId
) -> Response:
    return await render_detail(request, current, queue, request_id)


@router.post("/{request_id}/triage", dependencies=[Depends(verify_csrf)])
async def triage(
    request: Request,
    current: SignedIn,
    queue: Queue,
    request_id: RowId,
    # From a hidden field. If it is missing or not a number, someone changed the form by
    # hand, and the general error page is good enough for that.
    version: Annotated[int, Form()],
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


async def render_detail(
    request: Request,
    current: SignedIn,
    queue: RequestQueueService,
    request_id: int,
    values: dict[str, str] | None = None,
    problem: ValidationError | DepartmentUnavailable | AlreadyChanged | InvalidMove | None = None,
) -> Response:
    """The page of one request. `problem` is what went wrong with the `values` just sent."""
    care_request = await queue.get(request_id)
    error = None
    errors: dict[str, str] = {}
    status_code = 200
    if isinstance(problem, ValidationError):
        errors, status_code = field_errors(problem), 400
    elif isinstance(problem, DepartmentUnavailable):
        errors, status_code = {"department_id": problem.message}, 409
    elif problem is not None:
        error, status_code = CHANGED, 409
    if values is None:
        # A request that came back to triage starts with the earlier choices.
        department = care_request.department
        values = {
            "intent": care_request.intent or "",
            "department_id": str(department.id) if department else "",
        }
    context: dict[str, Any] = {
        "current": current,
        "care_request": care_request,
        "departments": await queue.department_choices() if care_request.can_triage else [],
        "intent_labels": INTENT_LABELS,
        "values": values,
        "errors": errors,
        "error": error,
    }
    return render_private(request, "request_queue/detail.html", context, status_code)
