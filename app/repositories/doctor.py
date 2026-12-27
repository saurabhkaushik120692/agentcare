"""Queries for the `doctors` table."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.models import Doctor
from app.repositories.base import BaseRepository


class DoctorRepository(BaseRepository[Doctor]):
    model = Doctor

    async def list_all(self) -> Sequence[Doctor]:
        """Every doctor, active or not, from A to Z, with their department loaded."""
        query = (
            select(Doctor)
            # One query with a JOIN. Without it, reading doctor.department would raise
            # (lazy="raise"); lazy loading would run one more query for every doctor.
            .options(joinedload(Doctor.department))
            # The id settles ties between doctors with the same name.
            .order_by(func.lower(Doctor.full_name), Doctor.id)
        )
        return (await self.db.scalars(query)).all()
