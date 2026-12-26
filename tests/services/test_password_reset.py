"""Tests for PasswordResetService against the real test database."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestContext
from app.core.errors import InvalidCredentials, InvalidLink, WeakPassword
from app.core.security import PasswordHasher, hash_token, new_token
from app.models import (
    AuditAction,
    AuditEvent,
    EmailKind,
    EmailOutbox,
    Role,
    TokenPurpose,
    User,
    UserSession,
)
from app.services.auth import AuthService, ClientInfo
from app.services.email_delivery import EmailDeliveryService
from app.services.password_reset import PasswordResetService
from tests.support.email import FakeEmailSender
from tests.support.factories import make_email, make_session, make_token, make_user
from tests.support.passwords import cheap_argon2

pytestmark = pytest.mark.anyio

OLD_PASSWORD = "the forgotten old password"
NEW_PASSWORD = "four quiet green lamps"


@pytest.fixture
def hasher() -> PasswordHasher:
    return PasswordHasher(cheap_argon2())


@pytest.fixture
def service(db_session: AsyncSession, hasher: PasswordHasher) -> PasswordResetService:
    return PasswordResetService(db_session, RequestContext(None), hasher)


async def queued(db: AsyncSession) -> list[EmailKind]:
    return list(await db.scalars(select(EmailOutbox.kind).order_by(EmailOutbox.id)))


async def add_link(db: AsyncSession, user: User, **token_fields: object) -> str:
    """Give `user` a reset link, as the worker does. Return its token."""
    token = new_token()
    fields = {"purpose": TokenPurpose.PASSWORD_RESET, **token_fields}
    db.add(make_token(user, token_hash=hash_token(token), **fields))
    await db.commit()
    return token


# --- Asking for a link ---


@pytest.mark.parametrize("role", list(Role))
async def test_an_activated_account_of_any_role_gets_a_reset_link(
    db_session: AsyncSession, service: PasswordResetService, role: Role
) -> None:
    db_session.add(make_user(role=role, password_hash="a-hash"))
    await db_session.commit()

    await service.request_reset("ANA@example.com")

    assert await queued(db_session) == [EmailKind.PASSWORD_RESET]


async def test_an_account_without_a_password_gets_an_activation_link(
    db_session: AsyncSession, service: PasswordResetService
) -> None:
    db_session.add(make_user())
    await db_session.commit()

    await service.request_reset("ana@example.com")

    assert await queued(db_session) == [EmailKind.ACTIVATION]


async def test_unknown_and_deactivated_accounts_get_nothing(
    db_session: AsyncSession, service: PasswordResetService
) -> None:
    db_session.add(make_user(password_hash="a-hash", is_active=False))
    await db_session.commit()

    await service.request_reset("ana@example.com")
    await service.request_reset("nobody@example.com")

    assert await queued(db_session) == []


async def test_asking_again_does_not_flood_the_inbox(
    db_session: AsyncSession, service: PasswordResetService
) -> None:
    user = make_user(password_hash="a-hash")
    # Other emails don't count: a stranger can cause this one with the sign-up form.
    db_session.add(make_email(user, kind=EmailKind.ALREADY_REGISTERED))
    await db_session.commit()

    for _ in range(3):
        await service.request_reset("ana@example.com")

    assert await queued(db_session) == [EmailKind.ALREADY_REGISTERED, EmailKind.PASSWORD_RESET]


# --- Using the link ---


async def test_reset_changes_the_password_and_signs_out_everywhere(
    db_session: AsyncSession, service: PasswordResetService, hasher: PasswordHasher
) -> None:
    user = make_user(password_hash=await hasher.hash(OLD_PASSWORD))
    other = make_user(email="ben@example.com", password_hash="a-hash")
    db_session.add_all([make_session(user), make_session(user), make_session(other)])
    first, second = await add_link(db_session, user), await add_link(db_session, user)
    assert await service.is_link_valid(first) is True  # looking does not use it

    await service.reset(first, NEW_PASSWORD)

    assert (await hasher.verify(NEW_PASSWORD, user.password_hash)).valid
    assert user.email_verified_at is not None
    # Only the other user is still signed in.
    assert list(await db_session.scalars(select(UserSession.user_id))) == [other.id]
    assert await queued(db_session) == [EmailKind.PASSWORD_CHANGED]
    event = (await db_session.scalars(select(AuditEvent))).one()
    assert (event.action, event.entity_id) == (AuditAction.PASSWORD_RESET, user.id)
    for token in (first, second):
        assert await service.is_link_valid(token) is False
        with pytest.raises(InvalidLink):
            await service.reset(token, "another long password")


async def test_the_owner_hears_about_every_change(
    db_session: AsyncSession, service: PasswordResetService
) -> None:
    user = make_user(password_hash="a-hash")

    for _ in range(2):
        await service.reset(await add_link(db_session, user), NEW_PASSWORD)

    assert await queued(db_session) == [EmailKind.PASSWORD_CHANGED] * 2


@pytest.mark.parametrize(
    ("user_fields", "token_fields"),
    [
        ({}, {"expires_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        ({}, {"used_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        ({}, {"purpose": TokenPurpose.ACTIVATION}),
        ({"is_active": False}, {}),
        ({"password_hash": None}, {}),
    ],
)
async def test_a_link_that_must_not_work(
    db_session: AsyncSession,
    service: PasswordResetService,
    user_fields: dict[str, object],
    token_fields: dict[str, object],
) -> None:
    fields: dict[str, object] = {"password_hash": "a-hash", **user_fields}
    user = make_user("ana@example.com", **fields)
    token = await add_link(db_session, user, **token_fields)
    before = user.password_hash

    assert await service.is_link_valid(token) is False
    with pytest.raises(InvalidLink):
        await service.reset(token, NEW_PASSWORD)

    assert user.password_hash == before
    assert await queued(db_session) == []


async def test_a_weak_password_changes_nothing_and_the_link_still_works(
    db_session: AsyncSession, service: PasswordResetService
) -> None:
    user = make_user(password_hash="a-hash")
    db_session.add(make_session(user))
    token = await add_link(db_session, user)

    with pytest.raises(WeakPassword, match="at least 15"):
        await service.reset(token, "too short")

    assert user.password_hash == "a-hash"
    assert await db_session.scalar(select(func.count()).select_from(UserSession)) == 1
    assert await service.is_link_valid(token) is True


# --- The whole journey ---


async def test_from_forgetting_to_signing_in(
    db_session: AsyncSession, service: PasswordResetService, hasher: PasswordHasher
) -> None:
    settings = Settings.model_validate({"db_password": SecretStr("unused")})
    auth = AuthService(db_session, hasher, settings)
    client = ClientInfo(ip_address=None, user_agent=None)
    sender = FakeEmailSender()
    worker = EmailDeliveryService(db_session, sender, settings)
    db_session.add(make_user(password_hash=await hasher.hash(OLD_PASSWORD)))
    await db_session.commit()
    old_session = await auth.login("ana@example.com", OLD_PASSWORD, client)

    await service.request_reset("ana@example.com")
    await worker.send_next()
    token = sender.sent[0].text.split("token=")[1].split()[0]
    await service.reset(token, NEW_PASSWORD)
    await worker.send_next()

    assert sender.sent[1].subject == "Your AgentCare password was changed"
    assert await auth.resolve(old_session.session_token) is None
    with pytest.raises(InvalidCredentials):
        await auth.login("ana@example.com", OLD_PASSWORD, client)
    assert await auth.login("ana@example.com", NEW_PASSWORD, client)
