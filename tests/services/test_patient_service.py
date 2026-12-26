"""Tests for PatientService: what staff see when they look for a patient."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import NotFound, PermissionDenied
from app.models import EmailKind, EmailStatus, Role
from app.schemas.patient import AccountStatus
from app.services.patients import SEARCH_LIMIT, PatientService
from tests.support.factories import make_email, make_profile, make_user

pytestmark = pytest.mark.anyio


@pytest.fixture
def service(db_session: AsyncSession) -> PatientService:
    return PatientService(db_session, RequestContext(Actor(user_id=1, role=Role.STAFF)))


@pytest.mark.parametrize("actor", [None, Actor(user_id=1, role=Role.PATIENT)])
async def test_only_staff_may_look(db_session: AsyncSession, actor: Actor | None) -> None:
    service = PatientService(db_session, RequestContext(actor))

    with pytest.raises(PermissionDenied):
        await service.search("ana")
    with pytest.raises(PermissionDenied):
        await service.get(1)


async def test_search_says_when_there_are_more(
    db_session: AsyncSession, service: PatientService
) -> None:
    for number in range(SEARCH_LIMIT + 1):
        db_session.add(make_profile(make_user(f"ana{number}@example.com")))
    await db_session.commit()

    result = await service.search("ana")

    assert len(result.patients) == SEARCH_LIMIT
    assert result.has_more
    assert not (await service.search("ana20@")).has_more


@pytest.mark.parametrize("text", ["", "a", " a ", "\0", "a\0"])
async def test_a_very_short_search_finds_nobody(
    db_session: AsyncSession, service: PatientService, text: str
) -> None:
    db_session.add(make_profile(make_user()))
    await db_session.commit()

    assert (await service.search(text)).patients == []


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({}, AccountStatus.NOT_ACTIVATED),
        ({"password_hash": "a-hash"}, AccountStatus.ACTIVE),
        ({"password_hash": "a-hash", "is_active": False}, AccountStatus.DEACTIVATED),
        ({"is_active": False}, AccountStatus.DEACTIVATED),
    ],
)
async def test_status(
    db_session: AsyncSession,
    service: PatientService,
    fields: dict[str, object],
    status: AccountStatus,
) -> None:
    profile = make_profile(make_user(**fields))  # pyright: ignore[reportArgumentType]
    db_session.add(profile)
    await db_session.commit()

    assert (await service.get(profile.id)).status is status


async def test_the_page_shows_the_latest_activation_email(
    db_session: AsyncSession, service: PatientService
) -> None:
    profile = make_profile(make_user())
    db_session.add(profile)
    await db_session.commit()
    assert (await service.get(profile.id)).activation_email is None

    db_session.add(make_email(profile.user, status=EmailStatus.FAILED, attempts=5))
    await db_session.flush()
    db_session.add(make_email(profile.user, status=EmailStatus.SENT, sent_at=datetime.now(UTC)))
    await db_session.flush()
    db_session.add(make_email(profile.user, kind=EmailKind.ALREADY_REGISTERED))
    await db_session.commit()

    email = (await service.get(profile.id)).activation_email
    assert email is not None
    assert email.status is EmailStatus.SENT


async def test_unknown_patient(service: PatientService) -> None:
    with pytest.raises(NotFound):
        await service.get(999_999)
