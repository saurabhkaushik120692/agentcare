"""Queries for the `escalations` table."""

from sqlalchemy import select

from app.models import Escalation
from app.repositories.base import BaseRepository


class EscalationRepository(BaseRepository[Escalation]):
    model = Escalation

    async def get_open(self, run_id: int) -> Escalation | None:
        """The run's unresolved escalation. A unique index allows at most one."""
        query = select(Escalation).where(
            Escalation.run_id == run_id, Escalation.resolved_at.is_(None)
        )
        return await self.db.scalar(query)
