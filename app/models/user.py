"""The `users` table: everyone who can sign in, whatever their role."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Index, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IntPK, TimestampMixin, enum_column


class Role(StrEnum):
    """What kind of user someone is. Permissions per role come later (ADR 0004).

    A StrEnum member is also a real str: Role.PATIENT == "patient" is True, so it
    works directly in templates, JSON and comparisons.
    """

    PATIENT = "patient"
    STAFF = "staff"
    DOCTOR = "doctor"
    ADMIN = "admin"


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[IntPK]
    # Kept exactly as typed. Uniqueness ignores case: see the index below the class.
    email: Mapped[str]
    full_name: Mapped[str]
    # Optional. Indexed so staff can find a walk-in patient by phone. Not unique:
    # family members often share one number.
    phone: Mapped[str | None] = mapped_column(index=True)
    # None until the user has a password: a walk-in registered by staff sets one
    # through the emailed activation link. Holds an Argon2 hash, never the password.
    password_hash: Mapped[str | None]
    role: Mapped[Role] = mapped_column(enum_column(Role, "role"))
    # Users are deactivated, never deleted, so their history stays intact (ADR 0005).
    # server_default: the database fills it in, so a row inserted by raw SQL (a seed
    # script, psql) is active too, not only rows inserted through the ORM.
    is_active: Mapped[bool] = mapped_column(server_default=true())
    email_verified_at: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]

    def __repr__(self) -> str:
        # Only the id and role: a repr ends up in logs and error reports, and an email
        # or name there would be personal data leaking into places we don't control.
        return f"<User id={self.id} role={self.role}>"


# One account per email address, ignoring case: "Ana@x.com" and "ana@x.com" can't
# both exist. An index on the expression lower(email), not on the column itself.
# It must be named by hand: the naming convention only knows how to name an index
# from a column, not from an expression.
Index("uq_users_lower_email", func.lower(User.email), unique=True)
