"""Queries with eager loading. Never commit and hold no business rules."""

from app.repositories.department import DepartmentRepository
from app.repositories.doctor import DoctorRepository
from app.repositories.email_outbox import EmailOutboxRepository
from app.repositories.patient_profile import PatientProfileRepository
from app.repositories.user import UserRepository
from app.repositories.user_session import SessionRepository
from app.repositories.user_token import UserTokenRepository

__all__ = [
    "DepartmentRepository",
    "DoctorRepository",
    "EmailOutboxRepository",
    "PatientProfileRepository",
    "SessionRepository",
    "UserRepository",
    "UserTokenRepository",
]
