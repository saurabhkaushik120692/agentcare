"""Role-based access control: which role may do what (ADR 0004).

Routes check permissions, never role names: `require_perm(Perm.MANAGE_USERS)`, not
"is admin". Changing what a role may do is then a one-line change in ROLE_PERMS,
with no route touched. New permissions are added here as features arrive.
"""

from enum import StrEnum

from app.models import Role


class Perm(StrEnum):
    # Patients: their own care requests, appointments and documents.
    SUBMIT_CARE_REQUEST = "submit_care_request"
    # Staff: work the queue of everyone's care requests (triage, booking, documents).
    MANAGE_CARE_REQUESTS = "manage_care_requests"
    # Staff: register walk-in patients, resend their link, correct their email.
    REGISTER_PATIENTS = "register_patients"
    # Admin: the hospital's departments and doctors.
    MANAGE_DEPARTMENTS = "manage_departments"
    # Admin: when each doctor can be booked.
    MANAGE_SLOTS = "manage_slots"
    # Admin: create staff, doctor and admin accounts; deactivate users.
    MANAGE_USERS = "manage_users"


_STAFF_PERMS = frozenset({Perm.MANAGE_CARE_REQUESTS, Perm.REGISTER_PATIENTS})

# frozenset: an immutable set, so no code can add a permission to a role at run time.
ROLE_PERMS: dict[Role, frozenset[Perm]] = {
    Role.PATIENT: frozenset({Perm.SUBMIT_CARE_REQUEST}),
    Role.STAFF: _STAFF_PERMS,
    # Doctors have staff permissions for now (agreed in ADR 0004).
    Role.DOCTOR: _STAFF_PERMS,
    # `|` on sets is union: everything staff can do, and more.
    Role.ADMIN: _STAFF_PERMS | {Perm.MANAGE_DEPARTMENTS, Perm.MANAGE_SLOTS, Perm.MANAGE_USERS},
}


def has_perm(role: Role, perm: Perm) -> bool:
    return perm in ROLE_PERMS[role]
