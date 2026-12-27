"""Admin pages: the hospital's departments."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import NameTaken
from app.core.permissions import Perm
from app.schemas.department import DepartmentForm
from app.services.departments import DepartmentService
from app.web.deps import RowId, SignedIn, get_department_service, require_perm, verify_csrf
from app.web.forms import field_errors
from app.web.templating import templates

# As on the patient pages, the permission is on the router, so no route can forget it.
router = APIRouter(
    prefix="/admin/departments",
    tags=["departments"],
    dependencies=[Depends(require_perm(Perm.MANAGE_DEPARTMENTS))],
)

Departments = Annotated[DepartmentService, Depends(get_department_service)]
FormText = Annotated[str, Form()]

# The message to show after a redirect: /admin/departments?done=created
DONE_MESSAGES = {
    "created": "Department added.",
    "saved": "Department saved.",
    "deactivated": "Department deactivated. It is no longer offered for new requests.",
    "reactivated": "Department reactivated.",
}


def back_to_list(done: str) -> Response:
    return RedirectResponse(f"/admin/departments?done={done}", status_code=303)


@router.get("")
async def list_page(
    request: Request, current: SignedIn, departments: Departments, done: str = ""
) -> Response:
    context = {
        "current": current,
        "departments": await departments.list_all(),
        "notice": DONE_MESSAGES.get(done),
    }
    return templates.TemplateResponse(request, "departments/list.html", context)


# --- Add ---


@router.get("/new")
async def new_page(request: Request, current: SignedIn) -> Response:
    context: dict[str, Any] = {"current": current, "values": {}, "errors": {}}
    return templates.TemplateResponse(request, "departments/form.html", context)


@router.post("/new", dependencies=[Depends(verify_csrf)])
async def create(
    request: Request,
    current: SignedIn,
    departments: Departments,
    name: FormText = "",
    description: FormText = "",
) -> Response:
    values = {"name": name, "description": description}
    try:
        await departments.create(DepartmentForm.model_validate(values))
    except (ValidationError, NameTaken) as exc:
        return form_again(request, {"current": current, "values": values}, exc)
    return back_to_list("created")


# --- Change ---


@router.get("/{department_id}")
async def edit_page(
    request: Request, current: SignedIn, departments: Departments, department_id: RowId
) -> Response:
    department = await departments.get(department_id)
    context: dict[str, Any] = {
        "current": current,
        "department": department,
        "values": {"name": department.name, "description": department.description or ""},
        "errors": {},
    }
    return templates.TemplateResponse(request, "departments/form.html", context)


@router.post("/{department_id}", dependencies=[Depends(verify_csrf)])
async def save(
    request: Request,
    current: SignedIn,
    departments: Departments,
    department_id: RowId,
    name: FormText = "",
    description: FormText = "",
) -> Response:
    values = {"name": name, "description": description}
    try:
        await departments.update(department_id, DepartmentForm.model_validate(values))
    except (ValidationError, NameTaken) as exc:
        context = {
            "current": current,
            "department": await departments.get(department_id),
            "values": values,
        }
        return form_again(request, context, exc)
    return back_to_list("saved")


@router.post("/{department_id}/deactivate", dependencies=[Depends(verify_csrf)])
async def deactivate(departments: Departments, department_id: RowId) -> Response:
    await departments.set_active(department_id, False)
    return back_to_list("deactivated")


@router.post("/{department_id}/reactivate", dependencies=[Depends(verify_csrf)])
async def reactivate(departments: Departments, department_id: RowId) -> Response:
    await departments.set_active(department_id, True)
    return back_to_list("reactivated")


def form_again(
    request: Request, context: dict[str, Any], problem: ValidationError | NameTaken
) -> Response:
    """Show the form again, with what was typed and a message next to each wrong field."""
    if isinstance(problem, NameTaken):
        errors, status_code = {"name": problem.message}, 409
    else:
        errors, status_code = field_errors(problem), 400
    return templates.TemplateResponse(
        request, "departments/form.html", {**context, "errors": errors}, status_code=status_code
    )
