"""Tests for PatientProfileRepository against the real test database."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import PatientProfileRepository
from tests.support.factories import make_profile, make_user

pytestmark = pytest.mark.anyio


@pytest.fixture
async def patients(db_session: AsyncSession) -> PatientProfileRepository:
    for name, email, phone in [
        ("Meera Nair", "meera@example.com", "+919876543210"),
        ("Arjun Nair", "arjun_n@example.com", "+919812345678"),
        ("Zoë Fischer", "zoe@example.org", "+4915112345678"),
    ]:
        db_session.add(make_profile(make_user(email, full_name=name, phone=phone)))
    db_session.add(make_user("staff@example.com", full_name="Sam Nair", role="staff"))
    await db_session.commit()
    db_session.expunge_all()  # forget the objects, so the search must load them itself
    return PatientProfileRepository(db_session)


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("nair", ["Arjun Nair", "Meera Nair"]),  # by name, and not the staff member
        ("NAIR mee", ["Meera Nair"]),  # any order, any case, parts of words
        ("zoe@example.org", ["Zoë Fischer"]),
        ("98765 43210", ["Meera Nair"]),
        ("098765-43210", ["Meera Nair"]),
        ("+91 (98765) 43210", ["Meera Nair"]),
        ("0091 98765 43210", ["Meera Nair"]),
        ("345678", ["Arjun Nair", "Zoë Fischer"]),  # the last digits are enough
        ("arjun_n", ["Arjun Nair"]),
        ("m%a", []),  # % is not a wildcard
        ("me_ra", []),  # nor is _
        ("nobody", []),
        ("00", []),  # nothing is left of it without the leading zeros: not "everyone"
    ],
)
async def test_search(patients: PatientProfileRepository, typed: str, found: list[str]) -> None:
    result = await patients.search(typed, limit=10)

    assert [profile.user.full_name for profile in result] == found


async def test_search_stops_at_the_limit(patients: PatientProfileRepository) -> None:
    assert len(await patients.search("example", limit=2)) == 2
