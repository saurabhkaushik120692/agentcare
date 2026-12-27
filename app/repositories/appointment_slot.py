"""Queries for the `appointment_slots` table."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.models import AppointmentSlot
from app.repositories.base import BaseRepository


class AppointmentSlotRepository(BaseRepository[AppointmentSlot]):
    model = AppointmentSlot

    async def lock(self, slot_id: int) -> AppointmentSlot | None:
        """Load a slot and lock its row until we commit (see UserRepository.lock)."""
        return await self.db.get(
            AppointmentSlot, slot_id, with_for_update=True, populate_existing=True
        )

    async def add_free(self, doctor_id: int, times: Sequence[tuple[datetime, datetime]]) -> int:
        """Add a slot for each start and end, and return how many were added.

        ON CONFLICT DO NOTHING: Postgres leaves out the rows that the exclusion constraint
        refuses, instead of failing. So there is no overlap check of our own that could
        miss what someone else is adding at this moment.

        Pass the times in order. Two series that are added at the same moment then wait for
        each other in one direction only, never each for the other (a deadlock).
        """
        if not times:
            return 0
        query = insert(AppointmentSlot).on_conflict_do_nothing().returning(AppointmentSlot.id)
        rows = [
            {"doctor_id": doctor_id, "starts_at": starts_at, "ends_at": ends_at}
            for starts_at, ends_at in times
        ]
        return len((await self.db.scalars(query, rows)).all())

    async def list_open(
        self, doctor_id: int, start: datetime, end: datetime
    ) -> Sequence[AppointmentSlot]:
        """The doctor's slots that overlap this period and are not withdrawn, in order.

        Written with the same tstzrange() and && as the exclusion constraint. So it finds
        exactly the slots that a new one would clash with, and Postgres can use its index.
        """
        query = (
            select(AppointmentSlot)
            .where(
                AppointmentSlot.doctor_id == doctor_id,
                func.tstzrange(AppointmentSlot.starts_at, AppointmentSlot.ends_at).op("&&")(
                    func.tstzrange(start, end)
                ),
                AppointmentSlot.withdrawn_at.is_(None),
            )
            .order_by(AppointmentSlot.starts_at)
        )
        return (await self.db.scalars(query)).all()
