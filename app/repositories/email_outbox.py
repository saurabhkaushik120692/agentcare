"""Queries for the `email_outbox` table."""

from datetime import datetime

from sqlalchemy import select

from app.models import EmailOutbox, EmailStatus
from app.repositories.base import BaseRepository


class EmailOutboxRepository(BaseRepository[EmailOutbox]):
    model = EmailOutbox

    async def lock_next_due(self, now: datetime) -> EmailOutbox | None:
        """Return the pending email that has been due the longest, locked, or None.

        FOR UPDATE locks the row until the caller commits or rolls back, so nobody else
        can take it meanwhile. SKIP LOCKED makes a second worker pass over locked rows
        and take the next one, instead of waiting. Together they turn a plain table into
        a queue that several workers can share without two taking the same email.

        The caller should move `next_attempt_at` forward and commit before it sends.
        Otherwise the lock, and a database connection, are held for as long as the mail
        server takes to answer.
        """
        query = (
            select(EmailOutbox)
            .where(EmailOutbox.status == EmailStatus.PENDING, EmailOutbox.next_attempt_at <= now)
            # The id settles ties, so the order is always the same.
            .order_by(EmailOutbox.next_attempt_at, EmailOutbox.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        return await self.db.scalar(query)
