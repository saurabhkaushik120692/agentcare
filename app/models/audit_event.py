"""The `audit_events` table: who did what, to which record, and when (ADR 0008)."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import IntFK, IntPK


class AuditAction(StrEnum):
    """Everything we record. New features add their actions here."""

    PATIENT_SELF_REGISTERED = "patient_self_registered"
    PATIENT_REGISTERED_BY_STAFF = "patient_registered_by_staff"
    ACTIVATION_EMAIL_RESENT = "activation_email_resent"
    PATIENT_EMAIL_CORRECTED = "patient_email_corrected"
    ACCOUNT_ACTIVATED = "account_activated"
    PASSWORD_RESET = "password_reset"
    DEPARTMENT_CREATED = "department_created"
    DEPARTMENT_CHANGED = "department_changed"
    DEPARTMENT_DEACTIVATED = "department_deactivated"
    DEPARTMENT_REACTIVATED = "department_reactivated"
    DOCTOR_CREATED = "doctor_created"
    DOCTOR_CHANGED = "doctor_changed"
    DOCTOR_DEACTIVATED = "doctor_deactivated"
    DOCTOR_REACTIVATED = "doctor_reactivated"
    SLOTS_ADDED = "slots_added"
    SLOT_WITHDRAWN = "slot_withdrawn"
    REQUEST_SUBMITTED = "request_submitted"
    REQUEST_STEP_COMPLETED = "request_step_completed"
    REQUEST_ESCALATED = "request_escalated"
    REQUEST_RESUMED = "request_resumed"
    REQUEST_RETURNED_TO_TRIAGE = "request_returned_to_triage"
    REQUEST_CANCELLED = "request_cancelled"


class AuditEvent(Base):
    """One thing that happened. Rows are only ever added, never changed or deleted.

    Write one with `audit.record()` (app/services/audit.py), not directly.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        # "Show everything that happened to this patient."
        Index("ix_audit_events_entity", "entity_type", "entity_id"),
    )

    id: Mapped[IntPK]
    # Who did it. None when nobody was signed in, as in self sign-up.
    # No ondelete: Postgres refuses to delete a user who appears here, so the trail
    # never loses its "who". We deactivate users anyway.
    actor_user_id: Mapped[IntFK | None] = mapped_column(ForeignKey("users.id"), index=True)
    # Plain text, without the CHECK our other enums have: every feature adds actions, and
    # each one would need a hand-written migration. Pyright checks the values in code.
    action: Mapped[str] = mapped_column(String(50))
    # Which record it was about: its table name and id, such as "users" and 42. Not a
    # foreign key, because a column can't point at several tables.
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[IntFK]
    # Extra facts, such as {"fields": ["email"]}. Ids and field names only, never the
    # values: this table is kept for ever and read by more people than the records are.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    # Finds the log lines of the request that did it.
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    def __repr__(self) -> str:
        return f"<AuditEvent id={self.id} action={self.action}>"
