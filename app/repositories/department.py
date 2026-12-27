"""Queries for the `departments` table."""

from collections.abc import Sequence

from sqlalchemy import func, select

from app.models import Department
from app.repositories.base import BaseRepository


class DepartmentRepository(BaseRepository[Department]):
    model = Department

    async def get_by_name(self, name: str) -> Department | None:
        """Find a department by its full name, ignoring case.

        lower() on both sides, like the unique index, so that index answers the query.
        """
        query = select(Department).where(func.lower(Department.name) == func.lower(name))
        return await self.db.scalar(query)

    async def list_all(self) -> Sequence[Department]:
        """Every department, active or not, from A to Z."""
        return (
            await self.db.scalars(select(Department).order_by(func.lower(Department.name)))
        ).all()
