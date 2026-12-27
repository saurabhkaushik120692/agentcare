"""The `care_requests` table: what a patient asked for, in their own words (ADR 0005)."""

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, TimestampMixin, enum_column
from app.models.department import Department
from app.models.patient_profile import PatientProfile
from app.models.user import User
from app.models.workflow_states import Intent

DESCRIPTION_MAX_LENGTH = 2000


class CareRequest(TimestampMixin, Base):
    """What was asked. How it is being handled is in `workflow_runs`.

    There is no status here. The status is that of the request's latest run, so the two
    can never disagree.
    """

    __tablename__ = "care_requests"
    __table_args__ = (
        # An appointment can't be booked without knowing where. For the other intents the
        # department is optional. While the intent is NULL the condition is NULL or true,
        # and a CHECK only refuses a row when its condition is false.
        CheckConstraint(
            "intent <> 'book' OR department_id IS NOT NULL", name="book_has_department"
        ),
    )

    id: Mapped[IntPK]
    # No ondelete here, so Postgres refuses to delete a patient who has requests.
    patient_id: Mapped[IntFK] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    # The patient themselves, or the staff member who wrote it down for them.
    submitted_by_user_id: Mapped[IntFK] = mapped_column(ForeignKey("users.id"))
    # Health information, and the only place it is stored: never copy it into logs, audit
    # events, workflow steps or emails.
    description: Mapped[str] = mapped_column(String(DESCRIPTION_MAX_LENGTH))
    # Both are None until triage.
    intent: Mapped[Intent | None] = mapped_column(enum_column(Intent, "intent"))
    department_id: Mapped[IntFK | None] = mapped_column(ForeignKey("departments.id"))

    patient: Mapped[PatientProfile] = relationship(lazy="raise")
    submitted_by: Mapped[User] = relationship(lazy="raise")
    department: Mapped[Department | None] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<CareRequest id={self.id} patient_id={self.patient_id}>"
