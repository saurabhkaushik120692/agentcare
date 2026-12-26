"""Tests for the EmailOutbox model against the real test database."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailKind, EmailOutbox, EmailStatus
from tests.support.factories import make_email, make_user

pytestmark = pytest.mark.anyio


async def test_new_email_is_pending_and_due_now(db_session: AsyncSession) -> None:
    email = make_email(make_user(), kind=EmailKind.ALREADY_REGISTERED)
    db_session.add(email)
    await db_session.flush()
    db_session.expunge_all()

    loaded = await db_session.get_one(EmailOutbox, email.id)

    assert loaded.kind is EmailKind.ALREADY_REGISTERED
    assert loaded.status is EmailStatus.PENDING
    assert loaded.attempts == 0
    assert loaded.next_attempt_at <= datetime.now(UTC)
    assert loaded.sent_at is None


async def test_sent_email_needs_a_sent_time(db_session: AsyncSession) -> None:
    db_session.add(make_email(make_user(), status=EmailStatus.SENT))

    with pytest.raises(IntegrityError, match="ck_email_outbox_sent_at_matches_status"):
        await db_session.flush()


async def test_unsent_email_cannot_have_a_sent_time(db_session: AsyncSession) -> None:
    db_session.add(make_email(make_user(), sent_at=datetime.now(UTC)))

    with pytest.raises(IntegrityError, match="ck_email_outbox_sent_at_matches_status"):
        await db_session.flush()
