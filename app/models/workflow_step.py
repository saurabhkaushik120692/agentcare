"""The `workflow_steps` table: the history of a run, one row per move (ADR 0006)."""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, enum_column
from app.models.workflow_run import WorkflowRun
from app.models.workflow_states import Move, Step


class WorkflowStep(Base):
    """One move that was made. Rows are only ever added, by transition().

    The audit log records that something happened, for every part of the app. This table
    also keeps what was decided, so the next step (a person now, an agent in phase 2) can
    build on it.
    """

    __tablename__ = "workflow_steps"

    id: Mapped[IntPK]
    run_id: Mapped[IntFK] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    # The step the run was at when the move was made, not the one it led to.
    step: Mapped[Step] = mapped_column(enum_column(Step, "step"))
    move: Mapped[Move] = mapped_column(enum_column(Move, "move"))
    # None when the app did it by itself, such as the emergency check.
    actor_user_id: Mapped[IntFK | None] = mapped_column(ForeignKey("users.id"))
    # What was decided, such as {"intent": "book", "department_id": 3}. Ids and choices
    # only, never the patient's words.
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    run: Mapped[WorkflowRun] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<WorkflowStep id={self.id} run_id={self.run_id} move={self.move}>"
