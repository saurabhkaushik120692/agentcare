"""Tests for EmailOutboxRepository against the real test database."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import EmailStatus, User
from app.repositories import EmailOutboxRepository
from tests.support.factories import make_email, make_user

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC)
EARLIER = NOW - timedelta(minutes=10)
MUCH_EARLIER = NOW - timedelta(hours=1)
LATER = NOW + timedelta(minutes=10)


async def test_takes_the_email_that_has_waited_longest(db_session: AsyncSession) -> None:
    user = make_user()
    newer = make_email(user, next_attempt_at=EARLIER)
    older = make_email(user, next_attempt_at=MUCH_EARLIER)
    db_session.add_all([newer, older])
    await db_session.flush()

    assert await EmailOutboxRepository(db_session).lock_next_due(NOW) is older


async def test_ignores_emails_that_are_finished_or_not_due_yet(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add_all(
        [
            make_email(user, next_attempt_at=LATER),
            make_email(
                user, next_attempt_at=EARLIER, status=EmailStatus.SENT, sent_at=MUCH_EARLIER
            ),
            make_email(user, next_attempt_at=EARLIER, status=EmailStatus.FAILED),
        ]
    )
    await db_session.flush()

    assert await EmailOutboxRepository(db_session).lock_next_due(NOW) is None


@pytest.fixture
async def two_due_emails(db_engine: AsyncEngine) -> AsyncIterator[list[int]]:
    """The ids of two due emails, really committed, oldest first.

    db_session can't be used here: its rows are never committed, so a second connection
    would not see them. These are deleted by hand afterwards instead.
    """
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        user = make_user(email="two-workers@example.com")
        first = make_email(user, next_attempt_at=MUCH_EARLIER)
        second = make_email(user, next_attempt_at=EARLIER)
        session.add_all([first, second])
        await session.commit()
        yield [first.id, second.id]
        # Postgres deletes the user's emails too (ON DELETE CASCADE).
        await session.delete(await session.get_one(User, user.id))
        await session.commit()


async def test_two_workers_never_take_the_same_email(
    db_engine: AsyncEngine, two_due_emails: list[int]
) -> None:
    # Two sessions, each with its own connection, like two worker processes.
    async with AsyncSession(db_engine) as worker_a, AsyncSession(db_engine) as worker_b:
        taken_by_a = await EmailOutboxRepository(worker_a).lock_next_due(NOW)
        # Worker A has not committed, so its email is still locked.
        taken_by_b = await EmailOutboxRepository(worker_b).lock_next_due(NOW)
        assert taken_by_a is not None
        assert taken_by_b is not None
        assert [taken_by_a.id, taken_by_b.id] == two_due_emails

        # A gives up without saving anything (a crash does the same): the lock is
        # released and the email can be taken again.
        await worker_a.rollback()
        await worker_b.rollback()
        retaken = await EmailOutboxRepository(worker_b).lock_next_due(NOW)
        assert retaken is not None
        assert retaken.id == two_due_emails[0]
