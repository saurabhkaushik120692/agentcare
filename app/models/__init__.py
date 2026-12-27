"""SQLAlchemy table classes. No business logic beyond small helpers.

Every model is imported here. Importing the package registers all tables on
Base.metadata, which is what Alembic compares with the database. A model missing
from this file looks "deleted" to autogenerate.
"""

from app.models.appointment_slot import AppointmentSlot
from app.models.audit_event import AuditAction, AuditEvent
from app.models.care_request import CareRequest
from app.models.department import Department
from app.models.doctor import Doctor
from app.models.email_outbox import EmailKind, EmailOutbox, EmailStatus
from app.models.escalation import Escalation, EscalationReason
from app.models.patient_profile import PatientProfile
from app.models.user import Role, User
from app.models.user_session import UserSession
from app.models.user_token import TokenPurpose, UserToken
from app.models.workflow_run import WorkflowRun
from app.models.workflow_states import FINAL_STATUSES, Intent, Move, RunStatus, Step
from app.models.workflow_step import WorkflowStep

__all__ = [
    "FINAL_STATUSES",
    "AppointmentSlot",
    "AuditAction",
    "AuditEvent",
    "CareRequest",
    "Department",
    "Doctor",
    "EmailKind",
    "EmailOutbox",
    "EmailStatus",
    "Escalation",
    "EscalationReason",
    "Intent",
    "Move",
    "PatientProfile",
    "Role",
    "RunStatus",
    "Step",
    "TokenPurpose",
    "User",
    "UserSession",
    "UserToken",
    "WorkflowRun",
    "WorkflowStep",
]
