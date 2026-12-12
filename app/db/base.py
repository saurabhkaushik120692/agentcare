"""The declarative Base class that every ORM model inherits from."""

from datetime import datetime

from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase

# How SQLAlchemy names constraints and indexes when we don't name them ourselves.
# Without this, Postgres invents names, and Alembic cannot reliably find them later
# to drop or change them. With it, every machine produces the same names, e.g.
# fk_appointments_slot_id_appointment_slots or uq_users_email.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Parent class of all models. Its `metadata` lists every table, for Alembic.

    Project rule (ADR 0002): every relationship() must use lazy="raise", and related
    rows are loaded explicitly with selectinload(). tests/db/test_base.py enforces it.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # A `Mapped[datetime]` column becomes TIMESTAMP WITH TIME ZONE (timestamptz),
    # so every stored time is an exact moment, kept in UTC.
    type_annotation_map = {  # noqa: RUF012 (SQLAlchemy reads this class attribute)
        datetime: DateTime(timezone=True),
    }
