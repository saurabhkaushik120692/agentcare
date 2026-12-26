"""Tests for RegistrationService against the real test database."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestContext
from app.core.errors import (
    InvalidCredentials,
    InvalidLink,
    WeakPassword,
)
from app.core.security import PasswordHasher, hash_token, new_token
from app.models import (
    AuditAction,
    AuditEvent,
    EmailKind,
    EmailOutbox,
    PatientProfile,
    Role,
    TokenPurpose,
    User,
)
from app.repositories import UserRepository
from app.schemas.registration import PatientDetails
from app.services.accounts import EMAIL_COOLDOWN
from app.services.auth import AuthService, ClientInfo
from app.services.email_delivery import EmailDeliveryService
from app.services.registration import RegistrationService
from tests.support.email import FakeEmailSender
from tests.support.factories import make_email, make_profile, make_token, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

PASSWORD = "four quiet green lamps"
DETAILS = PatientDetails.model_validate(
    {
        "full_name": "Ana Patient",
        "email": "ana@example.com",
        "phone": "+919876543210",
        "date_of_birth": "1990-01-31",
    }
)


@pytest.fixture
def hasher() -> PasswordHasher:
    return PasswordHasher(cheap_argon2())


@pytest.fixture
def service(db_session: AsyncSession, hasher: PasswordHasher) -> RegistrationService:
    # Nobody is signed in during sign-up and activation.
    return RegistrationService(db_session, RequestContext(actor=None), hasher)


async def queued(db: AsyncSession) -> list[EmailKind]:
    return list(await db.scalars(select(EmailOutbox.kind).order_by(EmailOutbox.id)))


async def audited(db: AsyncSession) -> list[str]:
    return list(await db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)))


async def let_cooldown_pass(db: AsyncSession) -> None:
    """Make every queued email look older than the cooldown."""
    earlier = datetime.now(UTC) - EMAIL_COOLDOWN - timedelta(seconds=1)
    await db.execute(update(EmailOutbox).values(created_at=earlier))
    await db.commit()


# --- Sign-up ---


async def test_sign_up_creates_a_patient_who_cannot_sign_in_yet(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    await service.sign_up(DETAILS)

    user = (await db_session.scalars(select(User))).one()
    assert (user.full_name, user.email, user.phone) == (
        "Ana Patient",
        "ana@example.com",
        "+919876543210",
    )
    assert user.role is Role.PATIENT
    assert user.password_hash is None
    assert user.email_verified_at is None
    profile = (await db_session.scalars(select(PatientProfile))).one()
    assert profile.user_id == user.id
    assert profile.date_of_birth == date(1990, 1, 31)
    assert profile.registered_by_user_id is None
    assert await queued(db_session) == [EmailKind.ACTIVATION]
    assert await audited(db_session) == [AuditAction.PATIENT_SELF_REGISTERED]


async def test_signing_up_again_corrects_the_details_and_sends_a_new_link(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    await service.sign_up(DETAILS)
    await let_cooldown_pass(db_session)

    await service.sign_up(
        DETAILS.model_copy(
            update={"full_name": "Ana Patel", "email": "ANA@example.com", "phone": "+919876500000"}
        )
    )

    user = (await db_session.scalars(select(User))).one()  # still one account
    assert user.full_name == "Ana Patel"
    assert user.phone == "+919876500000"
    assert await queued(db_session) == [EmailKind.ACTIVATION, EmailKind.ACTIVATION]


async def test_sign_up_never_changes_what_staff_entered(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    staff = make_user(email="staff@example.com", role=Role.STAFF)
    db_session.add(staff)
    await db_session.flush()
    walk_in = make_user(full_name="Checked By Staff")
    db_session.add(make_profile(walk_in, registered_by_user_id=staff.id))
    await db_session.commit()

    await service.sign_up(DETAILS)

    assert walk_in.full_name == "Checked By Staff"
    assert walk_in.phone is None
    assert await queued(db_session) == [EmailKind.ACTIVATION]


@pytest.mark.parametrize("role", [Role.PATIENT, Role.STAFF])
async def test_sign_up_with_an_active_account_only_emails_its_owner(
    db_session: AsyncSession, service: RegistrationService, role: Role
) -> None:
    owner = make_user(full_name="Real Owner", role=role, password_hash="a-hash")
    db_session.add(owner)
    await db_session.commit()

    await service.sign_up(DETAILS)

    assert owner.full_name == "Real Owner"
    assert owner.password_hash == "a-hash"
    assert await queued(db_session) == [EmailKind.ALREADY_REGISTERED]
    assert await audited(db_session) == []


async def test_sign_up_with_a_deactivated_account_does_nothing(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    db_session.add(make_user(is_active=False))
    await db_session.commit()

    await service.sign_up(DETAILS)

    assert await queued(db_session) == []


async def test_repeated_sign_ups_do_not_flood_the_inbox(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    for _ in range(3):
        await service.sign_up(DETAILS)

    assert await queued(db_session) == [EmailKind.ACTIVATION]


async def test_one_kind_of_email_does_not_hold_back_another(
    db_session: AsyncSession, service: RegistrationService
) -> None:
    owner = make_user(password_hash="a-hash")
    db_session.add(make_email(owner, kind=EmailKind.PASSWORD_RESET))
    await db_session.commit()

    await service.sign_up(DETAILS)

    assert await queued(db_session) == [EmailKind.PASSWORD_RESET, EmailKind.ALREADY_REGISTERED]


async def test_two_sign_ups_at_the_same_moment_make_one_account(
    db_session: AsyncSession, service: RegistrationService, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(make_profile(make_user()))
    await db_session.commit()
    real_lookup = UserRepository.lock_by_email
    calls = 0

    async def miss_the_first_time(self: UserRepository, email: str) -> User | None:
        """The other sign-up has not committed yet when we first look."""
        nonlocal calls
        calls += 1
        return None if calls == 1 else await real_lookup(self, email)

    monkeypatch.setattr(UserRepository, "lock_by_email", miss_the_first_time)

    await service.sign_up(DETAILS)

    assert calls == 2
    assert await db_session.scalar(select(func.count()).select_from(User)) == 1
    assert await queued(db_session) == [EmailKind.ACTIVATION]


# --- Activation ---


async def add_link(db: AsyncSession, user: User, **token_fields: object) -> str:
    """Give `user` an activation link, as the worker does. Return its token."""
    token = new_token()
    db.add(make_token(user, token_hash=hash_token(token), **token_fields))
    await db.commit()
    return token


async def test_activation_sets_the_password_and_ends_every_link(
    db_session: AsyncSession, service: RegistrationService, hasher: PasswordHasher
) -> None:
    user = make_user()
    first, second = await add_link(db_session, user), await add_link(db_session, user)
    assert await service.is_activation_link_valid(first) is True  # looking does not use it

    await service.activate(first, PASSWORD)

    assert (await hasher.verify(PASSWORD, user.password_hash)).valid
    assert user.email_verified_at is not None
    assert await audited(db_session) == [AuditAction.ACCOUNT_ACTIVATED]
    for token in (first, second):
        assert await service.is_activation_link_valid(token) is False
        with pytest.raises(InvalidLink):
            await service.activate(token, "another long password")


@pytest.mark.parametrize(
    ("user_fields", "token_fields"),
    [
        ({}, {"expires_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        ({}, {"used_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        ({}, {"purpose": TokenPurpose.PASSWORD_RESET}),
        ({"full_name": "Deactivated", "is_active": False}, {}),
        ({"full_name": "Already active", "password_hash": "a-hash"}, {}),
    ],
)
async def test_a_link_that_must_not_work(
    db_session: AsyncSession,
    service: RegistrationService,
    user_fields: dict[str, str],
    token_fields: dict[str, object],
) -> None:
    user = make_user(**user_fields)
    token = await add_link(db_session, user, **token_fields)
    before = user.password_hash

    assert await service.is_activation_link_valid(token) is False
    with pytest.raises(InvalidLink):
        await service.activate(token, PASSWORD)

    assert user.password_hash == before


async def test_an_unknown_link_does_not_work(service: RegistrationService) -> None:
    assert await service.is_activation_link_valid("made-up") is False
    with pytest.raises(InvalidLink):
        await service.activate("made-up", PASSWORD)


@pytest.mark.parametrize(
    ("password", "message"),
    [
        ("fourteen chars", "at least 15"),
        ("a" * 1025, "at most 1024"),
        ("ANA@hospital.example.com", "name or email"),
        ("ana maria patient", "name or email"),
    ],
)
async def test_a_weak_password_is_refused_and_the_link_still_works(
    db_session: AsyncSession, service: RegistrationService, password: str, message: str
) -> None:
    user = make_user(email="ana@hospital.example.com", full_name="Ana Maria Patient")
    token = await add_link(db_session, user)

    with pytest.raises(WeakPassword, match=message):
        await service.activate(token, password)

    assert user.password_hash is None
    assert await service.is_activation_link_valid(token) is True


# --- The whole journey ---


async def test_from_sign_up_to_signing_in(
    db_session: AsyncSession, service: RegistrationService, hasher: PasswordHasher
) -> None:
    settings = Settings.model_validate({"db_password": SecretStr("unused")})
    auth = AuthService(db_session, hasher, settings)
    client = ClientInfo(ip_address=None, user_agent=None)
    sender = FakeEmailSender()

    await service.sign_up(DETAILS)
    with pytest.raises(InvalidCredentials):
        await auth.login(DETAILS.email, PASSWORD, client)

    await EmailDeliveryService(db_session, sender, settings).send_next()  # the worker's part
    token = sender.sent[0].text.split("token=")[1].split()[0]
    await service.activate(token, PASSWORD)

    result = await auth.login(DETAILS.email, PASSWORD, client)
    assert result.session.role is Role.PATIENT
