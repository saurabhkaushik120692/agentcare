"""The `doctors` table: who a patient can have an appointment with (ADR 0005)."""

from sqlalchemy import ForeignKey, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, TimestampMixin
from app.models.department import Department


class Doctor(TimestampMixin, Base):
    """A doctor patients can be booked with.

    Not the same thing as a user with Role.DOCTOR. That is an account for signing in;
    this is an entry in the hospital's list, and a doctor who never signs in still has
    one. A `user_id` column will link the two once admins can create staff accounts.
    """

    __tablename__ = "doctors"

    id: Mapped[IntPK]
    # As shown to patients, title included: "Dr. Meera Nair". Not unique, because two
    # doctors can have the same name.
    full_name: Mapped[str]
    # Exactly one department each. No ondelete, so Postgres refuses to delete a department
    # that still has doctors. index=True: Postgres does not index foreign keys by itself,
    # and "the doctors in Cardiology" is what booking will ask.
    department_id: Mapped[IntFK] = mapped_column(ForeignKey("departments.id"), index=True)
    # Deactivated, never deleted: past appointments must still say who they were with.
    is_active: Mapped[bool] = mapped_column(server_default=true())

    department: Mapped[Department] = relationship(lazy="raise")

    def __repr__(self) -> str:
        # No name: this is a real person, and a repr ends up in logs.
        return f"<Doctor id={self.id} department_id={self.department_id}>"
