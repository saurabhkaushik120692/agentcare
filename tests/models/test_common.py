"""Tests for the shared model building blocks.

These compile a throwaway model to Postgres DDL (the CREATE TABLE statement) and
check the SQL, so they need no database and run in milliseconds.
"""

from enum import StrEnum

from sqlalchemy import ForeignKey, MetaData
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.schema import CreateTable

from app.db.base import NAMING_CONVENTION, Base
from app.models.common import IntFK, IntPK, TimestampMixin, enum_column


class Colour(StrEnum):
    RED = "red"
    DARK_BLUE = "dark_blue"


# A separate Base, so these test tables never end up in the app's Base.metadata
# (Alembic would then try to create them). It copies the real Base's settings, so
# the SQL matches what our real models produce.
class _TestBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = Base.type_annotation_map


class Widget(TimestampMixin, _TestBase):
    __tablename__ = "widgets"

    id: Mapped[IntPK]
    colour: Mapped[Colour] = mapped_column(enum_column(Colour, "colour"))


class Part(_TestBase):
    __tablename__ = "parts"

    id: Mapped[IntPK]
    widget_id: Mapped[IntFK] = mapped_column(ForeignKey("widgets.id"))


def ddl(model: type[_TestBase]) -> str:
    """The CREATE TABLE statement Postgres would receive, squashed onto one line."""
    sql = str(CreateTable(model.__table__).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type]
    return " ".join(sql.split())


def test_primary_key_is_bigint_identity() -> None:
    assert "id BIGINT GENERATED ALWAYS AS IDENTITY" in ddl(Widget)
    assert "CONSTRAINT pk_widgets PRIMARY KEY (id)" in ddl(Widget)


def test_foreign_key_is_bigint() -> None:
    assert "widget_id BIGINT NOT NULL" in ddl(Part)


def test_timestamps_are_timestamptz_filled_by_the_database() -> None:
    sql = ddl(Widget)

    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in sql
    assert "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in sql


def test_updated_at_is_refreshed_on_orm_updates() -> None:
    column = Widget.__table__.c.updated_at

    assert column.onupdate is not None


def test_enum_is_varchar_with_a_named_check_of_the_values() -> None:
    sql = ddl(Widget)

    # Sized to the longest value, "dark_blue".
    assert "colour VARCHAR(9) NOT NULL" in sql
    assert "CONSTRAINT ck_widgets_colour CHECK (colour IN ('red', 'dark_blue'))" in sql
