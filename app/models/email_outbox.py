"""The `email_outbox` table: emails waiting to be sent (ADR 0005, ADR 0008)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, TimestampMixin, enum_column
from app.models.user import User


class EmailKind(StrEnum):
    """Which email to send. The worker has one text per kind.

    A new kind needs a migration written by hand: the column's CHECK lists every value,
    and `alembic revision --autogenerate` does not notice when that list changes.
    """

    ACTIVATION = "activation"  # the link that lets a patient set their password
    # Someone signed up with an email that already has an active account.
    ALREADY_REGISTERED = "already_registered"
    PASSWORD_RESET = "password_reset"  # the link that lets a user choose a new password
    PASSWORD_CHANGED = "password_changed"  # tells the owner, in case it was not them


class EmailStatus(StrEnum):
    PENDING = "pending"  # waiting for its first try, or for a retry
    SENT = "sent"  # the mail server accepted it
    FAILED = "failed"  # we gave up after too many tries; a person must look


class EmailOutbox(TimestampMixin, Base):
    """One email to send: who gets it and which kind, not the finished text.

    A service adds the row in the same transaction as the change it is about, so an
    account and its activation email are saved together or not at all. The worker
    sends it later (the "transactional outbox" pattern).

    The text is left out on purpose. An activation email contains a working link, and
    we only ever store the hash of a link's token. The worker creates the token and
    writes the text just before sending, so the link never touches this table.
    """

    __tablename__ = "email_outbox"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        # "Sent" and "has a sent time" must always agree. In SQL, comparing two
        # conditions with = means "both true or both false".
        CheckConstraint("(status = 'sent') = (sent_at IS NOT NULL)", name="sent_at_matches_status"),
        # A partial index: it holds only the pending rows. The worker looks for due
        # emails every few seconds, and this stays tiny however many were ever sent.
        Index(
            "ix_email_outbox_due",
            "next_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[IntPK]
    # The user, not an email address: the worker reads the address when it sends, so
    # an address that staff correct in the meantime is used, and it is stored once.
    user_id: Mapped[IntFK] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[EmailKind] = mapped_column(enum_column(EmailKind, "kind"))
    status: Mapped[EmailStatus] = mapped_column(
        enum_column(EmailStatus, "status"), server_default=EmailStatus.PENDING.value
    )
    # How many times the worker has started sending this email.
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    # Not tried before this time. The worker moves it forward when it takes the row and
    # again after a failure, so each retry waits longer than the last.
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]
    # The kind of error, such as "SMTPConnectError". Never the server's full reply,
    # which can contain the patient's address.
    last_error: Mapped[str | None]

    user: Mapped[User] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<EmailOutbox id={self.id} kind={self.kind} status={self.status}>"
