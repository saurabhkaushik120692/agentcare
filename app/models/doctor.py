"""The `doctors` table: who a patient can have an appointment with (ADR 0005)."""

from sqlalchemy import ForeignKey, Index, func, true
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
    # As shown to patients, title included: "Dr. Meera Nair". Unique within a department:
    # see the index below the class.
    full_name: Mapped[str]
    # Exactly one department each. No ondelete, so Postgres refuses to delete a department
    # that still has doctors.
    department_id: Mapped[IntFK] = mapped_column(ForeignKey("departments.id"))
    # Deactivated, never deleted: past appointments must still say who they were with.
    is_active: Mapped[bool] = mapped_column(server_default=true())

    department: Mapped[Department] = relationship(lazy="raise")

    def __repr__(self) -> str:
        # No name: this is a real person, and a repr ends up in logs.
        return f"<Doctor id={self.id} department_id={self.department_id}>"


# Two doctors in different departments may share a name. In the same department, patients
# and staff could not tell them apart, so the second needs something extra: "Dr. Meera
# Nair (Paediatric)". It also stops a double click from adding the same doctor twice.
#
# department_id comes first, so this index also finds "the doctors in Cardiology", and the
# foreign key needs no index of its own.
Index(
    "uq_doctors_department_id_lower_full_name",
    Doctor.department_id,
    func.lower(Doctor.full_name),
    unique=True,
)
