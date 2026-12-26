"""Staff pages: find a patient, register a walk-in, help them activate their account."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Path, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import Conflict, EmailTaken
from app.core.permissions import Perm
from app.schemas.registration import EmailCorrection, PatientDetails
from app.services.patients import SEARCH_MIN_LENGTH, PatientService
from app.services.registration import RegistrationService
from app.web.deps import (
    AppSettings,
    SignedIn,
    get_patient_service,
    get_registration_service,
    require_perm,
    verify_csrf,
)
from app.web.forms import field_errors
from app.web.templating import templates

# The permission is on the router, so it covers every route below, and a route added
# later can't forget it.
router = APIRouter(
    prefix="/patients",
    tags=["patients"],
    dependencies=[Depends(require_perm(Perm.REGISTER_PATIENTS))],
)

Patients = Annotated[PatientService, Depends(get_patient_service)]
Registration = Annotated[RegistrationService, Depends(get_registration_service)]
# The largest value of a Postgres bigint. A larger number can't be anyone's id.
PatientId = Annotated[int, Path(ge=1, le=2**63 - 1)]

EMAILS_DIFFER = "The two email addresses are not the same."

# After a successful POST we redirect, so the message travels as a short code in the
# address: /patients/7?done=resent. Only these texts can appear, whatever the code says.
DONE_MESSAGES = {
    "registered": "Patient registered. We are emailing them a link to choose their password.",
    "resent": "We are emailing the patient a new link.",
    "corrected": "Email address corrected. The old links no longer work, and a new one is coming.",
}


def render(
    request: Request, template: str, context: dict[str, Any], status_code: int = 200
) -> Response:
    """Render a page that shows patients' data."""
    return templates.TemplateResponse(
        request,
        template,
        context,
        status_code=status_code,
        # Front-desk computers are shared. Without this, the Back button could show a
        # patient's page from the browser's cache after signing out.
        headers={"Cache-Control": "no-store"},
    )


def same_email(first: str, second: str) -> bool:
    return first.strip().casefold() == second.strip().casefold()


# --- Search ---


@router.get("")
async def search_page(
    request: Request,
    current: SignedIn,
    patients: Patients,
    q: Annotated[str, Query(max_length=200)] = "",
) -> Response:
    context = {
        "current": current,
        "q": q,
        "too_short": len(q.strip()) < SEARCH_MIN_LENGTH,
        "min_length": SEARCH_MIN_LENGTH,
        "result": await patients.search(q),
    }
    return render(request, "patients/search.html", context)


# --- Register a walk-in ---
# Before /{patient_id}: FastAPI takes the first route that matches, and would try to
# read "new" as an id.


@router.get("/new")
async def new_patient_page(request: Request, current: SignedIn) -> Response:
    context: dict[str, Any] = {"current": current, "values": {}, "errors": {}}
    return render(request, "patients/new.html", context)


@router.post("/new", dependencies=[Depends(verify_csrf)])
async def register_walk_in(
    request: Request,
    current: SignedIn,
    settings: AppSettings,
    registration: Registration,
    full_name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    email_again: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    date_of_birth: Annotated[str, Form()] = "",
) -> Response:
    values = {
        "full_name": full_name,
        "email": email,
        "email_again": email_again,
        "phone": phone,
        "date_of_birth": date_of_birth,
    }
    context: dict[str, Any] = {"current": current, "values": values}
    details = None
    errors: dict[str, str] = {}
    try:
        # PatientDetails has no email_again; pydantic ignores fields it doesn't know.
        details = PatientDetails.model_validate(
            values, context={"phone_region": settings.default_phone_region}
        )
    except ValidationError as exc:
        errors = field_errors(exc)
    if not same_email(email, email_again):
        errors["email_again"] = EMAILS_DIFFER
    if details is None or errors:
        return render(request, "patients/new.html", {**context, "errors": errors}, 400)

    try:
        patient_id = await registration.register_walk_in(details)
    except EmailTaken as exc:
        context |= {"errors": {"email": exc.message}, "existing_patient_id": exc.patient_id}
        return render(request, "patients/new.html", context, 409)
    return RedirectResponse(f"/patients/{patient_id}?done=registered", status_code=303)


# --- One patient ---


@router.get("/{patient_id}")
async def patient_page(
    request: Request, current: SignedIn, patients: Patients, patient_id: PatientId, done: str = ""
) -> Response:
    context = {
        "current": current,
        "patient": await patients.get(patient_id),
        "notice": DONE_MESSAGES.get(done),
    }
    return render(request, "patients/detail.html", context)


@router.post("/{patient_id}/resend", dependencies=[Depends(verify_csrf)])
async def resend_link(
    request: Request,
    current: SignedIn,
    patients: Patients,
    registration: Registration,
    patient_id: PatientId,
) -> Response:
    try:
        await registration.resend_activation(patient_id)
    except Conflict as exc:
        context = {
            "current": current,
            "patient": await patients.get(patient_id),
            "error": exc.message,
        }
        return render(request, "patients/detail.html", context, 409)
    return RedirectResponse(f"/patients/{patient_id}?done=resent", status_code=303)


@router.post("/{patient_id}/email", dependencies=[Depends(verify_csrf)])
async def correct_email(
    request: Request,
    current: SignedIn,
    patients: Patients,
    registration: Registration,
    patient_id: PatientId,
    email: Annotated[str, Form()] = "",
    email_again: Annotated[str, Form()] = "",
) -> Response:
    context: dict[str, Any] = {
        "current": current,
        "values": {"email": email, "email_again": email_again},
    }
    correction = None
    errors: dict[str, str] = {}
    try:
        correction = EmailCorrection(email=email)
    except ValidationError as exc:
        errors = field_errors(exc)
    if not same_email(email, email_again):
        errors["email_again"] = EMAILS_DIFFER
    if correction is None or errors:
        context |= {"patient": await patients.get(patient_id), "errors": errors}
        return render(request, "patients/detail.html", context, 400)

    try:
        await registration.correct_email(patient_id, correction.email)
    except EmailTaken as exc:
        context |= {
            "patient": await patients.get(patient_id),
            "errors": {"email": exc.message},
            "existing_patient_id": exc.patient_id,
        }
        return render(request, "patients/detail.html", context, 409)
    except Conflict as exc:
        context |= {"patient": await patients.get(patient_id), "error": exc.message}
        return render(request, "patients/detail.html", context, 409)
    return RedirectResponse(f"/patients/{patient_id}?done=corrected", status_code=303)
