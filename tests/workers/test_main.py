"""Tests for the worker's jobs."""

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import EmailKind
from app.workers.main import send_due_emails
from tests.support.email import FakeEmailSender
from tests.support.factories import make_email, make_user

pytestmark = pytest.mark.anyio


async def test_one_run_sends_every_due_email(db_session: AsyncSession) -> None:
    user = make_user(password_hash="a-hash")
    db_session.add_all([make_email(user, kind=EmailKind.ALREADY_REGISTERED) for _ in range(3)])
    await db_session.commit()
    # The job opens its own sessions. Put them on the test's connection, so they see its
    # rows and are rolled back with it.
    session_factory = async_sessionmaker(
        await db_session.connection(),
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    sender = FakeEmailSender()
    settings = Settings.model_validate({"db_password": SecretStr("unused")})

    await send_due_emails(session_factory, sender, settings)

    assert len(sender.sent) == 3
