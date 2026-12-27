"""SQLAlchemy table classes. No business logic beyond small helpers.

Every model is imported here. Importing the package registers all tables on
Base.metadata, which is what Alembic compares with the database. A model missing
from this file looks "deleted" to autogenerate.
"""

from app.models.audit_event import AuditAction, AuditEvent
from app.models.department import Department
from app.models.doctor import Doctor
from app.models.email_outbox import EmailKind, EmailOutbox, EmailStatus
from app.models.patient_profile import PatientProfile
from app.models.user import Role, User
from app.models.user_session import UserSession
from app.models.user_token import TokenPurpose, UserToken

__all__ = [
    "AuditAction",
    "AuditEvent",
    "Department",
    "Doctor",
    "EmailKind",
    "EmailOutbox",
    "EmailStatus",
    "PatientProfile",
    "Role",
    "TokenPurpose",
    "User",
    "UserSession",
    "UserToken",
]
