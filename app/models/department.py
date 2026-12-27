"""The `departments` table: the parts of the hospital a request can be sent to (ADR 0005)."""

from sqlalchemy import Index, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IntPK, TimestampMixin


class Department(TimestampMixin, Base):
    __tablename__ = "departments"

    id: Mapped[IntPK]
    # Shown to patients and staff. Uniqueness ignores case: see the index below the class.
    name: Mapped[str]
    # Helps staff choose the right department, e.g. "Heart and blood pressure".
    description: Mapped[str | None]
    # Departments are deactivated, never deleted, so old requests can still show where
    # they went. An inactive one is not offered for new requests.
    is_active: Mapped[bool] = mapped_column(server_default=true())

    def __repr__(self) -> str:
        return f"<Department id={self.id} name={self.name!r}>"


# "Cardiology" and "cardiology" can't both exist. Named by hand, because the naming
# convention can't name an index on an expression (as for users.email).
Index("uq_departments_lower_name", func.lower(Department.name), unique=True)
