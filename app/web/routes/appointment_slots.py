"""Admin pages: the times at which a doctor can be booked."""

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.errors import DoctorUnavailable, InvalidPeriod
from app.core.permissions import Perm
from app.schemas.appointment_slot import SLOT_MINUTES, SlotSeriesForm
from app.services.appointment_slots import AppointmentSlotService
from app.web.deps import (
    RowId,
    SignedIn,
    get_appointment_slot_service,
    require_perm,
    verify_csrf,
)
from app.web.forms import field_errors
from app.web.templating import templates

router = APIRouter(
    prefix="/admin/doctors/{doctor_id}/slots",
    tags=["appointment slots"],
    dependencies=[Depends(require_perm(Perm.MANAGE_SLOTS))],
)

Slots = Annotated[AppointmentSlotService, Depends(get_appointment_slot_service)]
FormText = Annotated[str, Form()]
Count = Annotated[int, Query(ge=0)]

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# What the empty form shows.
USUAL_SERIES: dict[str, Any] = {
    "weekdays": ["0", "1", "2", "3", "4"],
    "from_time": "09:00",
    "to_time": "13:00",
    "minutes": "30",
}


def read_week(text: str) -> date | None:
    """The day in ?week=2027-01-04. None, meaning this week, for anything we can't show."""
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return None
    # Near the years 1 and 9999, the week before or after doesn't exist.
    return day if 2000 <= day.year <= 2100 else None


def notice_for(done: str, added: int, skipped: int) -> str | None:
    if done == "withdrawn":
        return "Slot withdrawn. It is no longer offered."
    if done != "added":
        return None
    notice = f"{added} slot{'' if added == 1 else 's'} added."
    if skipped:
        notice += f" {skipped} skipped, because they overlap another slot or have already started."
    return notice


def back_to_week(doctor_id: int, day: date, query: str) -> Response:
    return RedirectResponse(f"/admin/doctors/{doctor_id}/slots?week={day}&{query}", status_code=303)


@router.get("")
async def week_page(
    request: Request,
    current: SignedIn,
    slots: Slots,
    doctor_id: RowId,
    week: str = "",
    done: str = "",
    added: Count = 0,
    skipped: Count = 0,
) -> Response:
    shown = await slots.week(doctor_id, read_week(week))
    monday = shown.days[-1].day - timedelta(days=6)
    context = {
        "current": current,
        "week": shown,
        "previous_week": monday - timedelta(days=7),
        "next_week": monday + timedelta(days=7),
        "notice": notice_for(done, added, skipped),
    }
    return templates.TemplateResponse(request, "appointment_slots/week.html", context)


# --- Add ---


async def render_form(
    request: Request,
    current: SignedIn,
    slots: AppointmentSlotService,
    doctor_id: int,
    values: dict[str, Any],
    problem: ValidationError | InvalidPeriod | DoctorUnavailable | None = None,
) -> Response:
    errors: dict[str, str] = {}
    status_code = 200
    if isinstance(problem, ValidationError):
        errors, status_code = field_errors(problem), 400
    elif isinstance(problem, InvalidPeriod):
        errors, status_code = {"first_day": problem.message}, 400
    elif isinstance(problem, DoctorUnavailable):
        status_code = 409  # the page itself says why, instead of showing the form
    context: dict[str, Any] = {
        "current": current,
        "doctor": await slots.doctor(doctor_id),
        "zone": slots.zone,
        "weekdays": WEEKDAYS,
        "lengths": [(minutes, f"{minutes} minutes") for minutes in SLOT_MINUTES],
        "values": values,
        "errors": errors,
    }
    return templates.TemplateResponse(
        request, "appointment_slots/new.html", context, status_code=status_code
    )


@router.get("/new")
async def new_page(request: Request, current: SignedIn, slots: Slots, doctor_id: RowId) -> Response:
    return await render_form(request, current, slots, doctor_id, USUAL_SERIES)


@router.post("/new", dependencies=[Depends(verify_csrf)])
async def add(
    request: Request,
    current: SignedIn,
    slots: Slots,
    doctor_id: RowId,
    # A form sends one "weekdays" for each ticked box, and none at all if no box is ticked.
    weekdays: Annotated[list[str] | None, Form()] = None,
    first_day: FormText = "",
    last_day: FormText = "",
    from_time: FormText = "",
    to_time: FormText = "",
    minutes: FormText = "",
) -> Response:
    values = {
        "first_day": first_day,
        "last_day": last_day,
        "weekdays": weekdays or [],
        "from_time": from_time,
        "to_time": to_time,
        "minutes": minutes,
    }
    try:
        form = SlotSeriesForm.model_validate(values)
        result = await slots.add_series(doctor_id, form)
    except (ValidationError, InvalidPeriod, DoctorUnavailable) as exc:
        return await render_form(request, current, slots, doctor_id, values, exc)
    query = f"done=added&added={result.added}&skipped={result.skipped}"
    return back_to_week(doctor_id, form.first_day, query)


# --- Withdraw ---


@router.post("/{slot_id}/withdraw", dependencies=[Depends(verify_csrf)])
async def withdraw(slots: Slots, doctor_id: RowId, slot_id: RowId) -> Response:
    day = await slots.withdraw(doctor_id, slot_id)
    return back_to_week(doctor_id, day, "done=withdrawn")
