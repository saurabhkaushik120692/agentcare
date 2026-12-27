"""Queries for the `workflow_runs` table.

They return a run together with its request, because pages show both and transition()
needs both.
"""

from collections.abc import Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.orm import aliased, contains_eager, joinedload

from app.models import CareRequest, PatientProfile, RunStatus, Step, WorkflowRun
from app.repositories.base import BaseRepository

# What the staff pages show of a request: also whose it is.
WITH_REQUEST_AND_PATIENT = joinedload(WorkflowRun.care_request).options(
    joinedload(CareRequest.department),
    joinedload(CareRequest.patient).joinedload(PatientProfile.user),
)


def _latest_runs() -> Select[WorkflowRun]:
    """The latest run of every request, with the request and its department loaded."""
    other = aliased(WorkflowRun)
    latest_id = (
        select(func.max(other.id))
        # A "correlated subquery": CareRequest is not selected here but in the query
        # around it, so Postgres answers this once for each request.
        .where(other.care_request_id == CareRequest.id)
        .correlate(CareRequest)
        .scalar_subquery()
    )
    return (
        select(WorkflowRun)
        .join(WorkflowRun.care_request)
        # Most requests have no department yet. An ordinary join would leave those out.
        .outerjoin(CareRequest.department)
        .options(contains_eager(WorkflowRun.care_request).contains_eager(CareRequest.department))
        .where(WorkflowRun.id == latest_id)
    )


class WorkflowRunRepository(BaseRepository[WorkflowRun]):
    model = WorkflowRun

    async def list_latest_for_user(self, user_id: int) -> Sequence[WorkflowRun]:
        """One run for each request of this patient, the newest request first."""
        query = (
            _latest_runs()
            .join(CareRequest.patient)
            .where(PatientProfile.user_id == user_id)
            .order_by(CareRequest.id.desc())
        )
        return (await self.db.scalars(query)).all()

    async def get_latest_for_user(self, care_request_id: int, user_id: int) -> WorkflowRun | None:
        """The latest run of a request, or None if the request is not this patient's.

        The owner is part of the query, so somebody else's request is simply not found.
        """
        query = (
            _latest_runs()
            .join(CareRequest.patient)
            .where(CareRequest.id == care_request_id, PatientProfile.user_id == user_id)
        )
        return await self.db.scalar(query)

    async def get_latest(self, care_request_id: int) -> WorkflowRun | None:
        """The latest run of anyone's request, for staff. Also loads who submitted it."""
        query = (
            select(WorkflowRun)
            .where(WorkflowRun.care_request_id == care_request_id)
            .order_by(WorkflowRun.id.desc())
            .limit(1)
            .options(
                WITH_REQUEST_AND_PATIENT,
                joinedload(WorkflowRun.care_request).joinedload(CareRequest.submitted_by),
            )
        )
        return await self.db.scalar(query)

    async def list_active(self, step: Step, *, limit: int) -> Sequence[WorkflowRun]:
        """The runs waiting for staff at this step, the oldest request first.

        By the request's age, not the run's last change: a request that was sent back to
        triage keeps its place in line.
        """
        query = (
            select(WorkflowRun)
            .where(WorkflowRun.current_step == step, WorkflowRun.status == RunStatus.ACTIVE)
            .order_by(WorkflowRun.care_request_id)
            .limit(limit)
            .options(WITH_REQUEST_AND_PATIENT)
        )
        return (await self.db.scalars(query)).all()

    async def count_active_by_step(self) -> dict[Step, int]:
        """How many runs are waiting at each step. A step without any is left out."""
        query = (
            select(WorkflowRun.current_step, func.count())
            .where(WorkflowRun.status == RunStatus.ACTIVE)
            .group_by(WorkflowRun.current_step)
        )
        return dict((await self.db.execute(query)).all())
