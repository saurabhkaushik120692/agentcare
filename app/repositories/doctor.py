"""Queries for the `doctors` table."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.models import Doctor
from app.repositories.base import BaseRepository


class DoctorRepository(BaseRepository[Doctor]):
    model = Doctor

    async def get_with_department(self, doctor_id: int) -> Doctor | None:
        query = select(Doctor).options(joinedload(Doctor.department)).where(Doctor.id == doctor_id)
        return await self.db.scalar(query)

    async def get_by_name(self, department_id: int, full_name: str) -> Doctor | None:
        """Find a doctor in one department by their full name, ignoring case."""
        query = select(Doctor).where(
            Doctor.department_id == department_id,
            func.lower(Doctor.full_name) == func.lower(full_name),
        )
        return await self.db.scalar(query)

    async def list_all(self) -> Sequence[Doctor]:
        """Every doctor, active or not, from A to Z, with their department loaded."""
        query = (
            select(Doctor)
            # One query with a JOIN. Without it, reading doctor.department would raise
            # (lazy="raise"); lazy loading would run one more query for every doctor.
            .options(joinedload(Doctor.department))
            # The id settles ties: doctors in different departments can share a name.
            .order_by(func.lower(Doctor.full_name), Doctor.id)
        )
        return (await self.db.scalars(query)).all()
