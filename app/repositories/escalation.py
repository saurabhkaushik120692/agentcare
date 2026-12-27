"""Queries for the `escalations` table."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.models import Escalation, EscalationReason
from app.repositories.base import BaseRepository
from app.repositories.workflow_run import WITH_REQUEST_AND_PATIENT


class EscalationRepository(BaseRepository[Escalation]):
    model = Escalation

    async def get_open(self, run_id: int) -> Escalation | None:
        """The run's unresolved escalation. A unique index allows at most one."""
        query = select(Escalation).where(
            Escalation.run_id == run_id, Escalation.resolved_at.is_(None)
        )
        return await self.db.scalar(query)

    async def list_open(self, *, limit: int) -> Sequence[Escalation]:
        """Possible emergencies first, then by age, with run, request and patient loaded."""
        query = (
            select(Escalation)
            .where(Escalation.resolved_at.is_(None))
            # The comparison is true or false, and Postgres sorts false before true.
            .order_by(Escalation.reason != EscalationReason.EMERGENCY_PHRASE, Escalation.id)
            .limit(limit)
            .options(joinedload(Escalation.run).options(WITH_REQUEST_AND_PATIENT))
        )
        return (await self.db.scalars(query)).all()

    async def count_open(self) -> int:
        query = select(func.count()).select_from(Escalation).where(Escalation.resolved_at.is_(None))
        return await self.db.scalar(query) or 0

    async def list_resolved(self, run_id: int) -> Sequence[Escalation]:
        """The run's earlier escalations, the newest first, with who resolved them."""
        query = (
            select(Escalation)
            .where(Escalation.run_id == run_id, Escalation.resolved_at.is_not(None))
            .order_by(Escalation.id.desc())
            .options(joinedload(Escalation.resolved_by))
        )
        return (await self.db.scalars(query)).all()
