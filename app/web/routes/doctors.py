"""Admin pages: the hospital's doctors."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import DepartmentUnavailable, NameTaken
from app.core.permissions import Perm
from app.schemas.doctor import DoctorForm, DoctorView
from app.services.doctors import DoctorService
from app.web.deps import RowId, SignedIn, get_doctor_service, require_perm, verify_csrf
from app.web.forms import field_errors
from app.web.templating import templates

router = APIRouter(
    prefix="/admin/doctors",
    tags=["doctors"],
    dependencies=[Depends(require_perm(Perm.MANAGE_DEPARTMENTS))],
)

Doctors = Annotated[DoctorService, Depends(get_doctor_service)]
FormText = Annotated[str, Form()]

# The message to show after a redirect: /admin/doctors?done=created
DONE_MESSAGES = {
    "created": "Doctor added.",
    "saved": "Doctor saved.",
    "deactivated": "Doctor deactivated. They are no longer offered for new appointments.",
    "reactivated": "Doctor reactivated.",
}


def back_to_list(done: str) -> Response:
    return RedirectResponse(f"/admin/doctors?done={done}", status_code=303)


async def render_form(
    request: Request,
    current: SignedIn,
    doctors: DoctorService,
    values: dict[str, str],
    *,
    doctor: DoctorView | None = None,
    problem: ValidationError | NameTaken | DepartmentUnavailable | None = None,
) -> Response:
    """The page for adding a doctor, or for changing `doctor`.

    `problem` is what went wrong with the values just sent, shown next to its field.
    """
    errors: dict[str, str] = {}
    status_code = 200
    if isinstance(problem, ValidationError):
        errors, status_code = field_errors(problem), 400
    elif isinstance(problem, NameTaken):
        errors, status_code = {"full_name": problem.message}, 409
    elif isinstance(problem, DepartmentUnavailable):
        errors, status_code = {"department_id": problem.message}, 409
    context: dict[str, Any] = {
        "current": current,
        "doctor": doctor,
        "departments": await doctors.department_choices(doctor.department.id if doctor else None),
        "values": values,
        "errors": errors,
    }
    return templates.TemplateResponse(
        request, "doctors/form.html", context, status_code=status_code
    )


@router.get("")
async def list_page(
    request: Request, current: SignedIn, doctors: Doctors, done: str = ""
) -> Response:
    context = {
        "current": current,
        "doctors": await doctors.list_all(),
        "notice": DONE_MESSAGES.get(done),
    }
    return templates.TemplateResponse(request, "doctors/list.html", context)


# --- Add ---


@router.get("/new")
async def new_page(request: Request, current: SignedIn, doctors: Doctors) -> Response:
    return await render_form(request, current, doctors, {})


@router.post("/new", dependencies=[Depends(verify_csrf)])
async def create(
    request: Request,
    current: SignedIn,
    doctors: Doctors,
    full_name: FormText = "",
    department_id: FormText = "",
) -> Response:
    values = {"full_name": full_name, "department_id": department_id}
    try:
        await doctors.create(DoctorForm.model_validate(values))
    except (ValidationError, NameTaken, DepartmentUnavailable) as exc:
        return await render_form(request, current, doctors, values, problem=exc)
    return back_to_list("created")


# --- Change ---


@router.get("/{doctor_id}")
async def edit_page(
    request: Request, current: SignedIn, doctors: Doctors, doctor_id: RowId
) -> Response:
    doctor = await doctors.get(doctor_id)
    values = {"full_name": doctor.full_name, "department_id": str(doctor.department.id)}
    return await render_form(request, current, doctors, values, doctor=doctor)


@router.post("/{doctor_id}", dependencies=[Depends(verify_csrf)])
async def save(
    request: Request,
    current: SignedIn,
    doctors: Doctors,
    doctor_id: RowId,
    full_name: FormText = "",
    department_id: FormText = "",
) -> Response:
    values = {"full_name": full_name, "department_id": department_id}
    try:
        await doctors.update(doctor_id, DoctorForm.model_validate(values))
    except (ValidationError, NameTaken, DepartmentUnavailable) as exc:
        doctor = await doctors.get(doctor_id)
        return await render_form(request, current, doctors, values, doctor=doctor, problem=exc)
    return back_to_list("saved")


@router.post("/{doctor_id}/deactivate", dependencies=[Depends(verify_csrf)])
async def deactivate(doctors: Doctors, doctor_id: RowId) -> Response:
    await doctors.set_active(doctor_id, False)
    return back_to_list("deactivated")


@router.post("/{doctor_id}/reactivate", dependencies=[Depends(verify_csrf)])
async def reactivate(doctors: Doctors, doctor_id: RowId) -> Response:
    await doctors.set_active(doctor_id, True)
    return back_to_list("reactivated")
