"""Tests for the development seed script."""

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import PasswordCheck, PasswordHasher
from app.models import Department, Doctor, PatientProfile, Role, User
from app.seed import (
    DEMO_DEPARTMENTS,
    DEMO_USERS,
    SeedError,
    seed_departments,
    seed_password,
    seed_users,
)
from tests.support.passwords import cheap_argon2

PASSWORD = "demo-password-123"


def settings(**overrides: object) -> Settings:
    """Settings with every value the seed checks given explicitly.

    Values passed in win over the environment and .env, so a developer's own .env
    (say, with AGENTCARE_APP_ENV=prod) can't change the outcome of these tests.
    """
    fields: dict[str, object] = {
        "db_password": SecretStr("x"),
        "app_env": "dev",
        "seed_password": None,
        **overrides,
    }
    return Settings.model_validate(fields)


def test_seed_password_is_returned_when_allowed() -> None:
    assert seed_password(settings(seed_password=PASSWORD)) == PASSWORD


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"app_env": "prod", "seed_password": PASSWORD}, "prod"),
        ({"seed_password": None}, "Set AGENTCARE_SEED_PASSWORD"),
        ({"seed_password": "short"}, "at least 12"),
    ],
)
def test_seed_refuses_to_run_when_not_allowed(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(SeedError, match=message):
        seed_password(settings(**overrides))


@pytest.mark.anyio
async def test_seed_creates_one_user_per_role(db_session: AsyncSession) -> None:
    hasher = PasswordHasher(cheap_argon2())

    created = await seed_users(db_session, hasher, PASSWORD)

    assert created == [demo.email for demo in DEMO_USERS]
    users = list(await db_session.scalars(select(User)))
    assert {user.role for user in users} == set(Role)
    for user in users:
        assert await hasher.verify(PASSWORD, user.password_hash) == PasswordCheck(valid=True)


@pytest.mark.anyio
async def test_running_the_seed_again_changes_nothing(db_session: AsyncSession) -> None:
    hasher = PasswordHasher(cheap_argon2())
    await seed_users(db_session, hasher, PASSWORD)
    hashes_before = {u.email: u.password_hash for u in await db_session.scalars(select(User))}

    created = await seed_users(db_session, hasher, "another-password-456")

    assert created == []
    hashes_after = {u.email: u.password_hash for u in await db_session.scalars(select(User))}
    assert hashes_after == hashes_before


@pytest.mark.anyio
async def test_seed_gives_only_the_patient_a_profile(db_session: AsyncSession) -> None:
    hasher = PasswordHasher(cheap_argon2())
    await seed_users(db_session, hasher, PASSWORD)
    query = select(User.email).join(PatientProfile, PatientProfile.user_id == User.id)

    assert list(await db_session.scalars(query)) == ["patient@example.com"]

    # A database seeded before profiles existed gets the missing one on the next run.
    await db_session.execute(delete(PatientProfile))
    await seed_users(db_session, hasher, PASSWORD)

    assert list(await db_session.scalars(query)) == ["patient@example.com"]


@pytest.mark.anyio
async def test_seed_creates_departments_with_doctors_once(db_session: AsyncSession) -> None:
    created = await seed_departments(db_session)

    for demo in DEMO_DEPARTMENTS:
        query = select(Doctor.full_name).join(Doctor.department).where(Department.name == demo.name)
        assert set(await db_session.scalars(query)) == set(demo.doctors)
        assert demo.name in created

    assert await seed_departments(db_session) == []


@pytest.mark.anyio
async def test_seed_fills_a_department_that_was_made_by_hand(db_session: AsyncSession) -> None:
    db_session.add(Department(name="cardiology", is_active=False))
    await db_session.commit()

    created = await seed_departments(db_session)

    assert "Cardiology" not in created
    assert "Dr. Meera Nair" in created
    by_hand = await db_session.scalar(select(Department).where(Department.name == "cardiology"))
    assert by_hand is not None
    assert not by_hand.is_active
