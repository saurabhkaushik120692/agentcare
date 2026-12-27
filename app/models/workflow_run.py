"""The `workflow_runs` table: how far the work on a care request has come (ADR 0006)."""

from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.care_request import CareRequest
from app.models.common import IntFK, IntPK, TimestampMixin, enum_column
from app.models.workflow_states import FINAL_STATUSES, RunStatus, Step

CANCEL_REASON_MAX_LENGTH = 500


class WorkflowRun(TimestampMixin, Base):
    """One attempt at handling a request. Trying again later makes a new run.

    Don't change `current_step` or `status` directly. transition() does that, after
    checking the rules, and it also writes the history and the audit event.
    """

    __tablename__ = "workflow_runs"

    id: Mapped[IntPK]
    care_request_id: Mapped[IntFK] = mapped_column(ForeignKey("care_requests.id"), index=True)
    current_step: Mapped[Step] = mapped_column(enum_column(Step, "current_step"))
    status: Mapped[RunStatus] = mapped_column(enum_column(RunStatus, "status"))
    # Why staff cancelled it. The patient reads this. None if the patient cancelled it
    # themselves, and for every run that is not cancelled.
    cancel_reason: Mapped[str | None] = mapped_column(String(CANCEL_REASON_MAX_LENGTH))
    # Counts the changes to this row. See __mapper_args__, which needs the "= mapped_column()":
    # with only a type, there would be no `version` variable to refer to.
    version: Mapped[int] = mapped_column()

    care_request: Mapped[CareRequest] = relationship(lazy="raise")

    # Optimistic locking. SQLAlchemy sets version to 1 on INSERT, and every UPDATE becomes
    #     UPDATE workflow_runs SET ..., version = 4 WHERE id = 7 AND version = 3
    # If someone else changed the row since we read it, no row matches, and SQLAlchemy
    # raises StaleDataError instead of silently overwriting their change.
    __mapper_args__: dict[str, Any] = {"version_id_col": version}  # noqa: RUF012

    def __repr__(self) -> str:
        return f"<WorkflowRun id={self.id} step={self.current_step} status={self.status}>"


# A request has at most one run that is not over. A partial index: Postgres puts only the
# rows matching the condition in it, so finished runs don't count.
Index(
    "uq_workflow_runs_open_care_request_id",
    WorkflowRun.care_request_id,
    unique=True,
    # Sorted, because a set has no fixed order and the migration should always look the same.
    postgresql_where=WorkflowRun.status.not_in(sorted(FINAL_STATUSES)),
)
