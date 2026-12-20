"""Building blocks shared by every model: the ID type, timestamps and enum columns.

Each table repeats the same few column definitions. Defining them once here keeps
the conventions from ADR 0005 in one place, so no table can quietly differ.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from sqlalchemy import BigInteger, Enum, Identity, func
from sqlalchemy.orm import Mapped, mapped_column

# The primary key of every table: BIGINT GENERATED ALWAYS AS IDENTITY.
#
# `Annotated[int, mapped_column(...)]` attaches column settings to a type, so a model
# writes just `id: Mapped[IntPK]` and gets all of them. Pyright still sees an int.
#
# always=True means Postgres always picks the number and rejects an INSERT that
# supplies its own id, so a hand-written id can never collide with a future one.
IntPK = Annotated[
    int,
    mapped_column(BigInteger, Identity(always=True), primary_key=True),
]

# The type of a column that points at another table's IntPK. It must be BIGINT too:
# a plain `Mapped[int]` would make a 32-bit INTEGER column, which overflows long
# before the BIGINT id it refers to.
IntFK = Annotated[int, mapped_column(BigInteger)]


class TimestampMixin:
    """Adds `created_at` and `updated_at` to a model.

    A mixin is a small class that a model inherits from only to pick up its columns:
    `class User(TimestampMixin, Base)`. It has no table of its own.

    Both times come from the database clock (`now()`), not from Python, so every row
    is stamped by one clock, whichever server or worker wrote it. Postgres `now()` is
    the start time of the transaction, so every row written in one transaction gets
    exactly the same time.
    """

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # onupdate: SQLAlchemy adds `updated_at = now()` to every UPDATE it sends for this
    # model. A raw SQL UPDATE written by hand does not get it (only a database trigger
    # would cover that, which we decided we don't need yet).
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def _enum_values(enum_class: type[StrEnum]) -> list[str]:
    """["patient", "staff", ...]: what SQLAlchemy stores for each member."""
    return [member.value for member in enum_class]


def enum_column[E: StrEnum](enum_class: type[E], name: str) -> Enum:
    """The column type for a StrEnum: text in the database, guarded by a CHECK.

    `role: Mapped[Role] = mapped_column(enum_column(Role, "role"))` creates
        role VARCHAR(7) NOT NULL,
        CONSTRAINT ck_users_role CHECK (role IN ('patient', 'staff', 'doctor', 'admin'))
    and Python reads and writes `Role` members, never bare strings.

    `name` becomes the constraint's name through our naming convention (ck_<table>_<name>).
    Alembic needs that stable name to find the constraint again when we change it.

    Remember: autogenerate does NOT notice a new enum member. Adding one needs a
    hand-written migration that drops and recreates the CHECK constraint.
    """
    return Enum(
        enum_class,
        name=name,
        # Plain VARCHAR + CHECK instead of a Postgres ENUM type (ADR 0005): a CHECK is
        # easy to change in a migration, a native enum type is not.
        native_enum=False,
        create_constraint=True,
        # Store the member's value ("patient"), not its name ("PATIENT").
        values_callable=_enum_values,
        # Reject a misspelt string in Python, before it ever reaches the database.
        validate_strings=True,
    )
