"""Queries for the `appointment_slots` table."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select

from app.models import AppointmentSlot
from app.repositories.base import BaseRepository


class AppointmentSlotRepository(BaseRepository[AppointmentSlot]):
    model = AppointmentSlot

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
