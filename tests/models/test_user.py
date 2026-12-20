"""Tests for the User model against the real test database (Postgres in Docker).

They check what the database itself enforces, because that is what still protects
us when two requests race or a script writes rows without our code.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User

pytestmark = pytest.mark.anyio


def make_user(email: str = "ana@example.com", **overrides: object) -> User:
    fields: dict[str, object] = {
        "email": email,
        "full_name": "Ana Patient",
        "role": Role.PATIENT,
        **overrides,
    }
    return User(**fields)


async def test_database_fills_in_id_defaults_and_timestamps(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()

    # All filled by Postgres, and read back in the same INSERT ... RETURNING.
    assert user.id > 0
    assert user.is_active is True
    assert user.created_at.tzinfo is not None
    assert user.updated_at == user.created_at


async def test_walk_in_patient_can_exist_without_a_password(db_session: AsyncSession) -> None:
    user = make_user(password_hash=None, phone="+91 98765 43210")
    db_session.add(user)
    await db_session.flush()

    assert user.password_hash is None


async def test_email_is_unique_ignoring_case(db_session: AsyncSession) -> None:
    db_session.add(make_user("ana@example.com"))
    await db_session.flush()

    db_session.add(make_user("Ana@Example.COM"))
    with pytest.raises(IntegrityError, match="uq_users_lower_email"):
        await db_session.flush()


async def test_two_users_may_share_a_phone_number(db_session: AsyncSession) -> None:
    db_session.add(make_user("ana@example.com", phone="+91 98765 43210"))
    db_session.add(make_user("ravi@example.com", phone="+91 98765 43210"))
    await db_session.flush()


async def test_role_is_read_back_as_the_enum(db_session: AsyncSession) -> None:
    user = make_user(role=Role.DOCTOR)
    db_session.add(user)
    await db_session.flush()
    # Forget the object, so get() below really reads the row from the database.
    db_session.expunge_all()

    loaded = await db_session.get_one(User, user.id)

    assert loaded.role is Role.DOCTOR


async def test_database_rejects_an_unknown_role(db_session: AsyncSession) -> None:
    # Raw SQL, like a seed script or psql would send: no Python enum to stop it, so
    # this proves the CHECK constraint in the database does. ("nurse" is short enough
    # for VARCHAR(7); a longer value would fail the length limit first.)
    insert = text(
        "INSERT INTO users (email, full_name, role) VALUES ('x@example.com', 'X', 'nurse')"
    )
    with pytest.raises(IntegrityError, match="ck_users_role"):
        await db_session.execute(insert)
