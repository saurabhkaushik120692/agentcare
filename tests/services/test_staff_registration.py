"""Tests for what staff do in RegistrationService: walk-in, resend, correct email."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import Actor, RequestContext
from app.core.errors import Conflict, EmailTaken, NotFound, PermissionDenied
from app.core.security import PasswordHasher, hash_token, new_token
from app.models import AuditAction, AuditEvent, EmailOutbox, PatientProfile, Role, User
from app.repositories import UserRepository
from app.schemas.registration import PatientDetails
from app.services.accounts import EMAIL_COOLDOWN
from app.services.email_delivery import EmailDeliveryService
from app.services.registration import RegistrationService
from tests.support.email import FakeEmailSender
from tests.support.factories import make_profile, make_token, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

DETAILS = PatientDetails.model_validate(
    {
        "full_name": "Wendy Walkin",
        "email": "wendy@example.com",
        "phone": "+919876543210",
        "date_of_birth": "1960-06-15",
    }
)


def service_for(db: AsyncSession, actor: Actor | None) -> RegistrationService:
    return RegistrationService(db, RequestContext(actor), PasswordHasher(cheap_argon2()))


@pytest.fixture
async def staff(db_session: AsyncSession) -> User:
    user = make_user(email="staff@example.com", role=Role.STAFF, password_hash="a-hash")
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.fixture
def service(db_session: AsyncSession, staff: User) -> RegistrationService:
    return service_for(db_session, Actor(staff.id, staff.role))


async def add_patient(db: AsyncSession, **user_fields: str) -> PatientProfile:
    profile = make_profile(make_user(**user_fields))
    db.add(profile)
    await db.commit()
    return profile


async def queued_emails(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(EmailOutbox)) or 0


async def test_walk_in_is_registered_by_the_signed_in_staff_member(
    db_session: AsyncSession, service: RegistrationService, staff: User
) -> None:
    patient_id = await service.register_walk_in(DETAILS)

    profile = await db_session.get_one(PatientProfile, patient_id)
    assert profile.registered_by_user_id == staff.id
    user = await db_session.get_one(User, profile.user_id)
    assert user.email == "wendy@example.com"
    assert user.role is Role.PATIENT
    assert user.password_hash is None
    assert await queued_emails(db_session) == 1
    event = (await db_session.scalars(select(AuditEvent))).one()
    assert event.action == AuditAction.PATIENT_REGISTERED_BY_STAFF
    assert (event.actor_user_id, event.entity_id) == (staff.id, profile.user_id)


async def test_walk_in_who_already_has_an_account(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    patient = await add_patient(db_session, email="WENDY@example.com")

    with pytest.raises(EmailTaken) as caught:
        await service.register_walk_in(DETAILS)

    assert caught.value.patient_id == patient.id  # so the page can link to them


async def test_walk_in_with_the_email_of_a_staff_member(service: RegistrationService) -> None:
    with pytest.raises(EmailTaken) as caught:
        await service.register_walk_in(DETAILS.model_copy(update={"email": "staff@example.com"}))

    assert caught.value.patient_id is None


async def test_an_email_that_is_taken_at_the_same_moment(
    db_session: AsyncSession, service: RegistrationService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_patient(db_session, email="wendy@example.com")
    # Only the id: a rollback in the service makes loaded objects unreadable.
    other_id = (await add_patient(db_session, email="other@example.com")).id

    async def finds_nobody(self: UserRepository, email: str) -> None:
        """The other registration was not committed yet when we looked."""

    monkeypatch.setattr(UserRepository, "get_by_email", finds_nobody)

    with pytest.raises(EmailTaken):
        await service.register_walk_in(DETAILS)
    with pytest.raises(EmailTaken):
        await service.correct_email(other_id, "wendy@example.com")


async def test_resend_waits_for_the_cooldown(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    patient_id = await service.register_walk_in(DETAILS)

    with pytest.raises(Conflict, match="less than 5 minutes ago"):
        await service.resend_activation(patient_id)

    earlier = datetime.now(UTC) - EMAIL_COOLDOWN - timedelta(seconds=1)
    await db_session.execute(update(EmailOutbox).values(created_at=earlier))
    await service.resend_activation(patient_id)

    assert await queued_emails(db_session) == 2


async def test_correcting_the_email_cancels_the_old_link_and_sends_a_new_one(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    sender = FakeEmailSender()
    settings = Settings.model_validate({"db_password": SecretStr("unused")})
    worker = EmailDeliveryService(db_session, sender, settings)
    patient_id = await service.register_walk_in(
        DETAILS.model_copy(update={"email": "wendi@example.com"})
    )
    await worker.send_next()

    await service.correct_email(patient_id, "wendy@example.com")
    await worker.send_next()

    assert [email.to for email in sender.sent] == ["wendi@example.com", "wendy@example.com"]
    old, new = (email.text.split("token=")[1].split()[0] for email in sender.sent)
    assert await service.is_activation_link_valid(old) is False
    assert await service.is_activation_link_valid(new) is True
    event = (await db_session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()))).first()
    assert event is not None
    assert event.action == AuditAction.PATIENT_EMAIL_CORRECTED
    assert event.details == {"fields": ["email"]}  # never the addresses themselves


async def test_correct_email_refuses_an_address_in_use_or_unchanged(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    patient = await add_patient(db_session, email="wendy@example.com")

    with pytest.raises(EmailTaken):
        await service.correct_email(patient.id, "Staff@example.com")
    with pytest.raises(Conflict, match="already the patient's"):
        await service.correct_email(patient.id, "Wendy@example.com")

    assert patient.user.email == "wendy@example.com"


async def test_an_activated_account_is_no_longer_staffs_to_change(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    patient = await add_patient(db_session, password_hash="a-hash")
    token = new_token()
    db_session.add(make_token(patient.user, token_hash=hash_token(token)))
    await db_session.commit()

    with pytest.raises(Conflict, match="already activated"):
        await service.resend_activation(patient.id)
    with pytest.raises(Conflict, match="already activated"):
        await service.correct_email(patient.id, "new@example.com")

    assert await queued_emails(db_session) == 0


async def test_unknown_patient(service: RegistrationService) -> None:
    with pytest.raises(NotFound):
        await service.resend_activation(999_999)


@pytest.mark.parametrize("role", [None, Role.PATIENT])
async def test_only_staff_may_do_any_of_this(db_session: AsyncSession, role: Role | None) -> None:
    patient = await add_patient(db_session)
    # Even the patient themselves may not use the staff actions on their own account.
    actor = Actor(patient.user_id, role) if role else None
    service = service_for(db_session, actor)

    with pytest.raises(PermissionDenied):
        await service.register_walk_in(DETAILS)
    with pytest.raises(PermissionDenied):
        await service.resend_activation(patient.id)
    with pytest.raises(PermissionDenied):
        await service.correct_email(patient.id, "new@example.com")
