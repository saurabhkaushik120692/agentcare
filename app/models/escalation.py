"""The `escalations` table: requests that need a person's attention first (ADR 0005)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, enum_column
from app.models.user import User
from app.models.workflow_run import WorkflowRun

NOTE_MAX_LENGTH = 500


class EscalationReason(StrEnum):
    EMERGENCY_PHRASE = "emergency_phrase"  # found by the check on submit
    STAFF_CONCERN = "staff_concern"  # someone reading the request was unsure


class Escalation(Base):
    """A pause in a run until someone has looked at it. Open while resolved_at is None."""

    __tablename__ = "escalations"
    __table_args__ = (
        # Two IS NULL answers, true or false, must be equal: either both are filled in or
        # neither is. So "resolved, but by whom?" can't happen.
        CheckConstraint(
            "(resolved_at IS NULL) = (resolved_by_user_id IS NULL)", name="resolved_by_someone"
        ),
    )

    id: Mapped[IntPK]
    run_id: Mapped[IntFK] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    reason: Mapped[EscalationReason] = mapped_column(enum_column(EscalationReason, "reason"))
    # What staff wrote when escalating. None for the automatic check.
    note: Mapped[str | None] = mapped_column(String(NOTE_MAX_LENGTH))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[datetime | None]
    resolved_by_user_id: Mapped[IntFK | None] = mapped_column(ForeignKey("users.id"))
    # What they found out. None if the patient ended the pause by cancelling.
    resolution_note: Mapped[str | None] = mapped_column(String(NOTE_MAX_LENGTH))

    run: Mapped[WorkflowRun] = relationship(lazy="raise")
    resolved_by: Mapped[User | None] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<Escalation id={self.id} run_id={self.run_id} reason={self.reason}>"


# At most one open escalation per run, as with the open runs of a request.
Index(
    "uq_escalations_open_run_id",
    Escalation.run_id,
    unique=True,
    postgresql_where=Escalation.resolved_at.is_(None),
)
