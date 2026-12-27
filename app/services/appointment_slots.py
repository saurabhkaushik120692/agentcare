"""When each doctor can be booked. For admins."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import DoctorUnavailable, InvalidPeriod, NotFound, SlotStarted
from app.core.permissions import Perm
from app.models import AuditAction, Doctor
from app.repositories import AppointmentSlotRepository, DoctorRepository
from app.schemas.appointment_slot import (
    SeriesResult,
    SlotDay,
    SlotSeriesForm,
    SlotView,
    SlotWeek,
)
from app.schemas.doctor import DoctorView
from app.services import audit

MAX_DAYS_AHEAD = 365


def slot_times(form: SlotSeriesForm, zone: ZoneInfo) -> Iterator[tuple[datetime, datetime]]:
    """The start and end of each slot, in UTC and in order.

    The clinic's clock only decides where each day begins and ends. In between we count in
    UTC, so a night in which the clocks change can't produce a slot of the wrong length.
    """
    length = timedelta(minutes=form.minutes)
    for day in form.days():
        start = datetime.combine(day, form.from_time, tzinfo=zone).astimezone(UTC)
        closing = datetime.combine(day, form.to_time, tzinfo=zone).astimezone(UTC)
        while start + length <= closing:
            yield start, start + length
            start += length


class AppointmentSlotService:
    def __init__(self, db: AsyncSession, ctx: RequestContext, zone: ZoneInfo) -> None:
        self.db = db
        self.ctx = ctx
        self.zone = zone  # the clinic's
        self.slots = AppointmentSlotRepository(db)
        self.doctors = DoctorRepository(db)

    async def doctor(self, doctor_id: int) -> DoctorView:
        """Raises NotFound."""
        self.ctx.require(Perm.MANAGE_SLOTS)
        return DoctorView.model_validate(await self._load_doctor(doctor_id))

    async def week(self, doctor_id: int, day: date | None = None) -> SlotWeek:
        """The doctor's open slots in the week of `day`, or in this week. Raises NotFound."""
        self.ctx.require(Perm.MANAGE_SLOTS)
        doctor = await self._load_doctor(doctor_id)
        now = datetime.now(self.zone)
        day = day or now.date()
        monday = day - timedelta(days=day.weekday())
        by_day: dict[date, list[SlotView]] = {monday + timedelta(days=n): [] for n in range(7)}
        rows = await self.slots.list_open(
            doctor_id, self._midnight(monday), self._midnight(monday + timedelta(days=7))
        )
        for row in rows:
            starts_at = row.starts_at.astimezone(self.zone)
            # setdefault, because a slot that began on Sunday night can end in this week.
            by_day.setdefault(starts_at.date(), []).append(
                SlotView(
                    id=row.id,
                    starts_at=starts_at,
                    ends_at=row.ends_at.astimezone(self.zone),
                    has_started=starts_at <= now,
                )
            )
        return SlotWeek(
            doctor=DoctorView.model_validate(doctor),
            days=[SlotDay(day=day, slots=slots) for day, slots in sorted(by_day.items())],
        )

    async def add_series(self, doctor_id: int, form: SlotSeriesForm) -> SeriesResult:
        """Add the slots, except those that overlap another one or have already started.

        Raises NotFound, DoctorUnavailable or InvalidPeriod.
        """
        self.ctx.require(Perm.MANAGE_SLOTS)
        doctor = await self._load_doctor(doctor_id)
        if not (doctor.is_active and doctor.department.is_active):
            raise DoctorUnavailable()
        now = datetime.now(self.zone)
        if form.first_day < now.date() or form.last_day > now.date() + timedelta(MAX_DAYS_AHEAD):
            raise InvalidPeriod()

        times = list(slot_times(form, self.zone))
        added = await self.slots.add_free(doctor_id, [pair for pair in times if pair[0] > now])
        result = SeriesResult(added=added, skipped=len(times) - added)
        if added:
            # One event for the series. One for each slot would bury everything else.
            details = {
                "first_day": form.first_day.isoformat(),
                "last_day": form.last_day.isoformat(),
                **result.model_dump(),
            }
            audit.record(self.db, self.ctx, AuditAction.SLOTS_ADDED, doctor, details)
        await self.db.commit()
        return result

    async def withdraw(self, doctor_id: int, slot_id: int) -> date:
        """Stop offering a slot, and return its day. Raises NotFound or SlotStarted.

        Doing it twice is fine: the second time changes nothing and is not audited.
        """
        self.ctx.require(Perm.MANAGE_SLOTS)
        # Locked, so that nobody can book the slot while it is being withdrawn. Whoever
        # books it must take the same lock.
        slot = await self.slots.lock(slot_id)
        if slot is None or slot.doctor_id != doctor_id:
            raise NotFound("We could not find this slot.")
        if slot.withdrawn_at is None:
            now = datetime.now(UTC)
            if slot.starts_at <= now:
                raise SlotStarted()
            slot.withdrawn_at = now
            audit.record(self.db, self.ctx, AuditAction.SLOT_WITHDRAWN, slot)
        await self.db.commit()
        return slot.starts_at.astimezone(self.zone).date()

    async def _load_doctor(self, doctor_id: int) -> Doctor:
        doctor = await self.doctors.get_with_department(doctor_id)
        if doctor is None:
            raise NotFound("We could not find this doctor.")
        return doctor

    def _midnight(self, day: date) -> datetime:
        return datetime.combine(day, time.min, tzinfo=self.zone)
