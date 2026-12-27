"""Queries with eager loading. Never commit and hold no business rules."""

from app.repositories.appointment_slot import AppointmentSlotRepository
from app.repositories.care_request import CareRequestRepository
from app.repositories.department import DepartmentRepository
from app.repositories.doctor import DoctorRepository
from app.repositories.email_outbox import EmailOutboxRepository
from app.repositories.escalation import EscalationRepository
from app.repositories.patient_profile import PatientProfileRepository
from app.repositories.user import UserRepository
from app.repositories.user_session import SessionRepository
from app.repositories.user_token import UserTokenRepository
from app.repositories.workflow_run import WorkflowRunRepository

__all__ = [
    "AppointmentSlotRepository",
    "CareRequestRepository",
    "DepartmentRepository",
    "DoctorRepository",
    "EmailOutboxRepository",
    "EscalationRepository",
    "PatientProfileRepository",
    "SessionRepository",
    "UserRepository",
    "UserTokenRepository",
    "WorkflowRunRepository",
]
