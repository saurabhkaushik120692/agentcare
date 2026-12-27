"""Queries for the `care_requests` table."""

from collections.abc import Sequence

from sqlalchemy import select

from app.models import FINAL_STATUSES, CareRequest, WorkflowRun
from app.repositories.base import BaseRepository


class CareRequestRepository(BaseRepository[CareRequest]):
    model = CareRequest

    async def list_open(self, patient_id: int) -> Sequence[CareRequest]:
        """The patient's requests that are still being worked on."""
        query = (
            select(CareRequest)
            # A request has at most one open run, so the join never returns it twice.
            .join(WorkflowRun, WorkflowRun.care_request_id == CareRequest.id)
            .where(
                CareRequest.patient_id == patient_id,
                WorkflowRun.status.not_in(FINAL_STATUSES),
            )
            .order_by(CareRequest.id)
        )
        return (await self.db.scalars(query)).all()
