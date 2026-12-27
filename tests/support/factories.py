"""Small helpers that build valid model objects for tests.

Each test overrides only the fields it cares about, so the test shows what matters
and doesn't break when an unrelated required column is added later.
"""

import hashlib
import secrets
from datetime import UTC, date, datetime, timedelta

from app.models import (
    AppointmentSlot,
    CareRequest,
    Department,
    Doctor,
    EmailKind,
    EmailOutbox,
    Escalation,
    EscalationReason,
    PatientProfile,
    Role,
    RunStatus,
    Step,
    TokenPurpose,
    User,
    UserSession,
    UserToken,
    WorkflowRun,
)


def make_user(email: str = "ana@example.com", **overrides: object) -> User:
    fields: dict[str, object] = {
        "email": email,
        "full_name": "Ana Patient",
        "role": Role.PATIENT,
        **overrides,
    }
    return User(**fields)


def random_token_hash() -> bytes:
    """The SHA-256 of a fresh random token: 32 bytes, as the tables expect."""
    return hashlib.sha256(secrets.token_bytes(32)).digest()


def make_session(user: User, **overrides: object) -> UserSession:
    fields: dict[str, object] = {
        "user": user,
        "token_hash": random_token_hash(),
        "csrf_token": secrets.token_urlsafe(32),
        "expires_at": datetime.now(UTC) + timedelta(days=7),
        **overrides,
    }
    return UserSession(**fields)


def make_token(user: User, **overrides: object) -> UserToken:
    fields: dict[str, object] = {
        "user": user,
        "purpose": TokenPurpose.ACTIVATION,
        "token_hash": random_token_hash(),
        "expires_at": datetime.now(UTC) + timedelta(hours=72),
        **overrides,
    }
    return UserToken(**fields)


def make_email(user: User, **overrides: object) -> EmailOutbox:
    fields: dict[str, object] = {"user": user, "kind": EmailKind.ACTIVATION, **overrides}
    return EmailOutbox(**fields)


def make_profile(user: User, **overrides: object) -> PatientProfile:
    fields: dict[str, object] = {"user": user, "date_of_birth": date(1990, 1, 31), **overrides}
    return PatientProfile(**fields)


def make_department(name: str = "Cardiology", **overrides: object) -> Department:
    fields: dict[str, object] = {"name": name, **overrides}
    return Department(**fields)


def make_doctor(department: Department, **overrides: object) -> Doctor:
    fields: dict[str, object] = {
        "department": department,
        "full_name": "Dr. Meera Nair",
        **overrides,
    }
    return Doctor(**fields)


def make_slot(doctor: Doctor, **overrides: object) -> AppointmentSlot:
    """Half an hour, a week from now. A test with several slots must set their times."""
    starts_at = datetime.now(UTC) + timedelta(days=7)
    fields: dict[str, object] = {
        "doctor": doctor,
        "starts_at": starts_at,
        "ends_at": starts_at + timedelta(minutes=30),
        **overrides,
    }
    return AppointmentSlot(**fields)


def make_care_request(patient: PatientProfile, **overrides: object) -> CareRequest:
    """A request the patient submitted themselves, not triaged yet."""
    fields: dict[str, object] = {
        "patient": patient,
        "submitted_by": patient.user,
        "description": "I would like to see someone about my knee.",
        **overrides,
    }
    return CareRequest(**fields)


def make_run(care_request: CareRequest, **overrides: object) -> WorkflowRun:
    fields: dict[str, object] = {
        "care_request": care_request,
        "current_step": Step.TRIAGE,
        "status": RunStatus.ACTIVE,
        **overrides,
    }
    return WorkflowRun(**fields)


def make_escalation(run: WorkflowRun, **overrides: object) -> Escalation:
    fields: dict[str, object] = {
        "run": run,
        "reason": EscalationReason.STAFF_CONCERN,
        **overrides,
    }
    return Escalation(**fields)
