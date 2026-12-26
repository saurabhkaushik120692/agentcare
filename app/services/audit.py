"""Writing the audit trail (ADR 0008).

from app.services import audit
audit.record(self.db, self.ctx, AuditAction.ACCOUNT_ACTIVATED, user)
"""

from typing import Any

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.db.base import Base
from app.models import AuditAction, AuditEvent


def record(
    db: AsyncSession,
    ctx: RequestContext,
    action: AuditAction,
    entity: Base,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit event about `entity` to the current transaction.

    It does not commit. The caller's own commit saves the change and its event together,
    so there is never one without the other.

    `details` may hold ids and field names, never names, emails or other personal values.
    """
    # The primary key as a tuple, such as (42,). None until the row has been INSERTed.
    identity = inspect(entity).identity
    if identity is None:
        raise ValueError("flush the entity before auditing it, so that it has an id")
    db.add(
        AuditEvent(
            actor_user_id=ctx.actor.user_id if ctx.actor else None,
            action=action,
            entity_type=entity.__tablename__,
            entity_id=identity[0],
            details=details or {},
            request_id=ctx.request_id,
        )
    )
