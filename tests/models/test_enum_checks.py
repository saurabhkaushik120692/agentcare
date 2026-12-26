"""Every enum column's CHECK in the database must list exactly the enum's values.

`alembic revision --autogenerate` does not notice when a value is added to an enum. So
without this test, forgetting the migration would only show up as an error in production.
"""

import re

import pytest
from sqlalchemy import Enum, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User

pytestmark = pytest.mark.anyio

# Every model shares one metadata object, so any of them leads to all the tables.
ENUM_COLUMNS = [
    (table.name, column.name, column.type)
    for table in User.metadata.sorted_tables
    for column in table.columns
    if isinstance(column.type, Enum)
]


@pytest.mark.parametrize(
    ("table", "column", "enum"), ENUM_COLUMNS, ids=[f"{t}.{c}" for t, c, _ in ENUM_COLUMNS]
)
async def test_the_check_lists_every_value(
    db_session: AsyncSession, table: str, column: str, enum: Enum
) -> None:
    definition = await db_session.scalar(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
        {"name": f"ck_{table}_{column}"},
    )

    assert definition is not None
    # Postgres shows the CHECK as: ... ARRAY['pending'::character varying, 'sent'::...
    assert set(re.findall(r"'([^']*)'", definition)) == set(enum.enums)
