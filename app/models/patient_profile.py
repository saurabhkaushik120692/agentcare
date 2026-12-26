"""The `patient_profiles` table: what we know about a user who is a patient (ADR 0005)."""

from datetime import date

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, TimestampMixin
from app.models.user import User


class PatientProfile(TimestampMixin, Base):
    """The patient's side of a user account, one per patient.

    A separate table because staff, doctors and admins sign in too but have none of this.
    Name, email and phone stay on `users`, which every role has.

    There is no "activated" column. A patient who has not activated their account is one
    whose user has no password_hash, so the two can never disagree.
    """

    __tablename__ = "patient_profiles"
    __table_args__ = (
        # Catches slips such as the year 0198 or 1085. "Not in the future" is checked in
        # the form instead: a CHECK should not depend on today's date.
        CheckConstraint("date_of_birth >= '1900-01-01'", name="date_of_birth_plausible"),
    )

    id: Mapped[IntPK]
    # unique=True makes this one-to-one: a user has at most one profile.
    user_id: Mapped[IntFK] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    # A DATE, without a time or time zone: a birthday is the same day everywhere.
    date_of_birth: Mapped[date]
    # The staff member who registered a walk-in. None: the patient signed up themselves.
    registered_by_user_id: Mapped[IntFK | None] = mapped_column(ForeignKey("users.id"))

    # Two columns point at users, so SQLAlchemy must be told which one this follows.
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")

    def __repr__(self) -> str:
        return f"<PatientProfile id={self.id} user_id={self.user_id}>"
