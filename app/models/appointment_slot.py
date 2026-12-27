"""The `appointment_slots` table: when a doctor can be booked (ADR 0005)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, TimestampMixin
from app.models.doctor import Doctor


class AppointmentSlot(TimestampMixin, Base):
    """A time at which one patient can see this doctor.

    There is no "is it taken?" column. That follows from the appointments, so the two can
    never disagree.
    """

    __tablename__ = "appointment_slots"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        # A doctor can't be in two places at once. A unique index only finds equal values,
        # but these must not even overlap, such as 9:00-9:30 and 9:15-9:45. An exclusion
        # constraint compares each new row with the others, using the operators we give it.
        # It refuses the row if another one has the same doctor (=) and an overlapping
        # time (&&).
        #
        # tstzrange() makes a range that includes its start but not its end, so a slot may
        # begin at the moment the one before it ends. A withdrawn slot doesn't count.
        #
        # It works through an index of the type GiST, which also answers "this doctor's
        # slots in this week", so doctor_id needs no index of its own. For the = on a
        # number, GiST needs the Postgres extension btree_gist, which the migration installs.
        ExcludeConstraint(
            (text("doctor_id"), "="),
            (text("tstzrange(starts_at, ends_at)"), "&&"),
            where=text("withdrawn_at IS NULL"),
            using="gist",
            name="ex_appointment_slots_doctor_id_overlap",
        ),
    )

    id: Mapped[IntPK]
    doctor_id: Mapped[IntFK] = mapped_column(ForeignKey("doctors.id"))
    # Like every time in the database, these are moments, not clock readings. Pages convert
    # them to the clinic's time zone.
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    # Set when the doctor is not available after all. Not deleted, because a cancelled
    # appointment may still point to it.
    withdrawn_at: Mapped[datetime | None]

    doctor: Mapped[Doctor] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<AppointmentSlot id={self.id} doctor_id={self.doctor_id}>"
