"""Tests for EmailDeliveryService against the real test database."""

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import hash_token
from app.models import EmailKind, EmailOutbox, EmailStatus, TokenPurpose, UserToken
from app.services.email_delivery import (
    CLAIM_DURATION,
    MAX_ATTEMPTS,
    RETRY_DELAYS,
    EmailDeliveryService,
)
from tests.support.email import FakeEmailSender
from tests.support.factories import make_email, make_user

pytestmark = pytest.mark.anyio

SETTINGS = Settings.model_validate(
    {"db_password": SecretStr("unused"), "public_base_url": "https://care.example.com"}
)
# Longer than any test takes, far shorter than the delays being checked.
TOLERANCE = timedelta(seconds=20)


@pytest.fixture
def sender() -> FakeEmailSender:
    return FakeEmailSender()


@pytest.fixture
def service(db_session: AsyncSession, sender: FakeEmailSender) -> EmailDeliveryService:
    return EmailDeliveryService(db_session, sender, SETTINGS)


async def save(db: AsyncSession, email: EmailOutbox) -> EmailOutbox:
    db.add(email)
    await db.commit()
    return email


async def test_nothing_to_send(service: EmailDeliveryService, sender: FakeEmailSender) -> None:
    assert await service.send_next() is False
    assert sender.sent == []


async def test_activation_email_carries_a_working_link(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    user = make_user(full_name="You won! evil.example")
    row = await save(db_session, make_email(user))

    assert await service.send_next() is True

    [email] = sender.sent
    assert email.to == user.email
    # The name is typed by a visitor, so it must never appear in an email.
    assert "evil.example" not in email.subject + email.text
    found = re.search(r"^https://care\.example\.com/activate\?token=(\S+)$", email.text, re.M)
    assert found is not None
    token = await db_session.scalar(select(UserToken).where(UserToken.user_id == user.id))
    assert token is not None
    assert token.token_hash == hash_token(found[1])
    assert token.purpose is TokenPurpose.ACTIVATION
    assert abs(token.expires_at - datetime.now(UTC) - timedelta(hours=72)) < TOLERANCE

    assert row.status is EmailStatus.SENT
    assert row.sent_at is not None
    assert row.attempts == 1
    assert await service.send_next() is False  # and it is not sent twice


async def test_already_registered_email_links_to_signing_in_and_to_resetting(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    user = make_user(password_hash="a-hash")
    await save(db_session, make_email(user, kind=EmailKind.ALREADY_REGISTERED))

    await service.send_next()

    assert "https://care.example.com/login\n" in sender.sent[0].text
    assert "https://care.example.com/forgot-password\n" in sender.sent[0].text
    assert await db_session.scalar(select(func.count()).select_from(UserToken)) == 0


async def test_password_reset_email_carries_a_link_for_one_hour(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    user = make_user(password_hash="a-hash")
    await save(db_session, make_email(user, kind=EmailKind.PASSWORD_RESET))

    await service.send_next()

    text = sender.sent[0].text
    found = re.search(r"^https://care\.example\.com/reset-password\?token=(\S+)$", text, re.M)
    assert found is not None
    assert "expires in 60 minutes" in text
    token = (await db_session.scalars(select(UserToken))).one()
    assert token.token_hash == hash_token(found[1])
    # The purpose keeps the two kinds of link apart: neither works on the other's page.
    assert token.purpose is TokenPurpose.PASSWORD_RESET
    assert abs(token.expires_at - datetime.now(UTC) - timedelta(hours=1)) < TOLERANCE


async def test_password_changed_email_has_no_token(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    user = make_user(password_hash="a-hash")
    await save(db_session, make_email(user, kind=EmailKind.PASSWORD_CHANGED))

    await service.send_next()

    assert "https://care.example.com/forgot-password\n" in sender.sent[0].text
    assert await db_session.scalar(select(func.count()).select_from(UserToken)) == 0


@pytest.mark.parametrize("changes", [{}, {"password_hash": "a-hash", "is_active": False}])
async def test_drops_a_reset_email_for_an_account_that_can_not_use_it(
    db_session: AsyncSession,
    service: EmailDeliveryService,
    sender: FakeEmailSender,
    changes: dict[str, Any],
) -> None:
    await save(db_session, make_email(make_user(**changes), kind=EmailKind.PASSWORD_RESET))

    assert await service.send_next() is True

    assert sender.sent == []
    assert await db_session.scalar(select(func.count()).select_from(UserToken)) == 0


@pytest.mark.parametrize("changes", [{"password_hash": "a-hash"}, {"is_active": False}])
async def test_drops_an_activation_email_that_is_no_longer_needed(
    db_session: AsyncSession,
    service: EmailDeliveryService,
    sender: FakeEmailSender,
    changes: dict[str, Any],
) -> None:
    await save(db_session, make_email(make_user(**changes)))

    assert await service.send_next() is True

    assert sender.sent == []
    assert await db_session.scalar(select(func.count()).select_from(EmailOutbox)) == 0
    assert await db_session.scalar(select(func.count()).select_from(UserToken)) == 0


@pytest.mark.parametrize("failures_before", range(MAX_ATTEMPTS - 1))
async def test_each_failure_waits_longer_before_the_next_try(
    db_session: AsyncSession,
    service: EmailDeliveryService,
    sender: FakeEmailSender,
    failures_before: int,
) -> None:
    row = await save(db_session, make_email(make_user(), attempts=failures_before))
    sender.failing = True

    assert await service.send_next() is True

    assert row.status is EmailStatus.PENDING
    assert row.attempts == failures_before + 1
    assert row.last_error == "ExternalServiceError"
    wait = row.next_attempt_at - datetime.now(UTC)
    assert abs(wait - RETRY_DELAYS[failures_before]) < TOLERANCE


async def test_gives_up_after_the_last_attempt(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    row = await save(db_session, make_email(make_user(), attempts=MAX_ATTEMPTS - 1))
    sender.failing = True

    await service.send_next()

    assert row.status is EmailStatus.FAILED
    assert await service.send_next() is False


async def test_a_bug_in_one_email_does_not_stop_the_next(
    db_session: AsyncSession,
    service: EmailDeliveryService,
    sender: FakeEmailSender,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = await save(db_session, make_email(make_user()))
    good_user = make_user(email="ben@example.com", password_hash="a-hash")
    await save(db_session, make_email(good_user, kind=EmailKind.ALREADY_REGISTERED))

    def broken_text(*args: object, **kwargs: object) -> None:
        raise KeyError("ana@example.com")

    monkeypatch.setattr("app.services.email_delivery.activation_email", broken_text)

    with caplog.at_level(logging.WARNING):
        assert await service.send_next() is True
    assert await service.send_next() is True

    assert broken.status is EmailStatus.PENDING
    assert broken.last_error == "KeyError"
    assert caplog.records[0].exc_info  # a bug is logged with its traceback
    assert [email.to for email in sender.sent] == ["ben@example.com"]
    # The token made for the broken email was rolled back with it.
    assert await db_session.scalar(select(func.count()).select_from(UserToken)) == 0


class DyingSender:
    """Acts like a worker process that is killed while it is sending."""

    async def send(self, email: object) -> None:
        raise KeyboardInterrupt


async def test_an_email_is_retried_after_the_worker_dies(db_session: AsyncSession) -> None:
    row = await save(db_session, make_email(make_user()))

    with pytest.raises(KeyboardInterrupt):
        await EmailDeliveryService(db_session, DyingSender(), SETTINGS).send_next()

    # Still waiting, but claimed: nobody else takes it until the claim runs out.
    assert row.status is EmailStatus.PENDING
    assert row.attempts == 1
    assert abs(row.next_attempt_at - datetime.now(UTC) - CLAIM_DURATION) < TOLERANCE


async def test_an_email_that_keeps_killing_the_worker_is_given_up(
    db_session: AsyncSession, service: EmailDeliveryService, sender: FakeEmailSender
) -> None:
    row = await save(db_session, make_email(make_user(), attempts=MAX_ATTEMPTS))

    assert await service.send_next() is True

    assert row.status is EmailStatus.FAILED
    assert row.last_error == "Interrupted"
    assert sender.sent == []
