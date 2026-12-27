"""Patient pages: ask for care, and follow your own requests."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import AlreadyChanged, InvalidMove, TooManyOpenRequests
from app.core.permissions import Perm
from app.models.care_request import DESCRIPTION_MAX_LENGTH
from app.schemas.care_request import CareRequestForm
from app.services.care_requests import CareRequestService
from app.web.deps import (
    AppSettings,
    RowId,
    SignedIn,
    get_care_request_service,
    require_perm,
    verify_csrf,
)
from app.web.forms import field_errors
from app.web.templating import render_private

router = APIRouter(
    prefix="/my/requests",
    tags=["my requests"],
    dependencies=[Depends(require_perm(Perm.SUBMIT_CARE_REQUEST))],
)

CareRequests = Annotated[CareRequestService, Depends(get_care_request_service)]

# The message to show after a redirect: /my/requests/7?done=submitted
DONE_MESSAGES = {
    "submitted": "We have received your request.",
    "cancelled": "Your request is cancelled.",
}


@router.get("")
async def list_page(request: Request, current: SignedIn, care_requests: CareRequests) -> Response:
    context = {"current": current, "care_requests": await care_requests.list_mine()}
    return render_private(request, "my_requests/list.html", context)


# --- Submit ---


@router.get("/new")
async def new_page(request: Request, current: SignedIn, settings: AppSettings) -> Response:
    context: dict[str, Any] = {
        "current": current,
        "emergency_number": settings.emergency_number,
        "max_length": DESCRIPTION_MAX_LENGTH,
        "values": {},
        "errors": {},
    }
    return render_private(request, "my_requests/new.html", context)


@router.post("/new", dependencies=[Depends(verify_csrf)])
async def submit(
    request: Request,
    current: SignedIn,
    settings: AppSettings,
    care_requests: CareRequests,
    description: Annotated[str, Form()] = "",
) -> Response:
    context: dict[str, Any] = {
        "current": current,
        "emergency_number": settings.emergency_number,
        "max_length": DESCRIPTION_MAX_LENGTH,
        "values": {"description": description},
        "errors": {},
    }
    try:
        request_id = await care_requests.submit(CareRequestForm(description=description))
    except ValidationError as exc:
        context["errors"] = field_errors(exc)
        return render_private(request, "my_requests/new.html", context, 400)
    except TooManyOpenRequests as exc:
        context["error"] = exc.message
        return render_private(request, "my_requests/new.html", context, 409)
    return RedirectResponse(f"/my/requests/{request_id}?done=submitted", status_code=303)


# --- One request ---


@router.get("/{request_id}")
async def detail_page(
    request: Request,
    current: SignedIn,
    settings: AppSettings,
    care_requests: CareRequests,
    request_id: RowId,
    done: str = "",
) -> Response:
    context = {
        "current": current,
        "emergency_number": settings.emergency_number,
        "care_request": await care_requests.get_mine(request_id),
        "notice": DONE_MESSAGES.get(done),
    }
    return render_private(request, "my_requests/detail.html", context)


@router.post("/{request_id}/cancel", dependencies=[Depends(verify_csrf)])
async def cancel(
    request: Request,
    current: SignedIn,
    settings: AppSettings,
    care_requests: CareRequests,
    request_id: RowId,
) -> Response:
    try:
        await care_requests.cancel_mine(request_id)
    except (InvalidMove, AlreadyChanged) as exc:
        context = {
            "current": current,
            "emergency_number": settings.emergency_number,
            "care_request": await care_requests.get_mine(request_id),
            "error": exc.message,
        }
        return render_private(request, "my_requests/detail.html", context, 409)
    return RedirectResponse(f"/my/requests/{request_id}?done=cancelled", status_code=303)
