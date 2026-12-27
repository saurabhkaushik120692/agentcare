"""Tests for the role-to-permission mapping and RequestContext."""

import pytest

from app.core.context import Actor
from app.core.permissions import ROLE_PERMS, Perm, has_perm
from app.models import Role


def test_every_role_has_an_entry() -> None:
    # A role missing from ROLE_PERMS would make has_perm raise KeyError for it.
    assert set(ROLE_PERMS) == set(Role)


@pytest.mark.parametrize(
    ("role", "perm", "allowed"),
    [
        (Role.PATIENT, Perm.SUBMIT_CARE_REQUEST, True),
        (Role.PATIENT, Perm.MANAGE_CARE_REQUESTS, False),
        (Role.PATIENT, Perm.REGISTER_PATIENTS, False),
        (Role.PATIENT, Perm.MANAGE_USERS, False),
        (Role.STAFF, Perm.MANAGE_CARE_REQUESTS, True),
        (Role.STAFF, Perm.REGISTER_PATIENTS, True),
        (Role.STAFF, Perm.MANAGE_DEPARTMENTS, False),
        (Role.STAFF, Perm.MANAGE_USERS, False),
        (Role.STAFF, Perm.MANAGE_SLOTS, False),
        (Role.DOCTOR, Perm.MANAGE_CARE_REQUESTS, True),
        (Role.DOCTOR, Perm.MANAGE_USERS, False),
        (Role.ADMIN, Perm.MANAGE_CARE_REQUESTS, True),
        (Role.ADMIN, Perm.REGISTER_PATIENTS, True),
        (Role.ADMIN, Perm.MANAGE_DEPARTMENTS, True),
        (Role.ADMIN, Perm.MANAGE_SLOTS, True),
        (Role.ADMIN, Perm.MANAGE_USERS, True),
    ],
)
def test_has_perm(role: Role, perm: Perm, allowed: bool) -> None:
    assert has_perm(role, perm) is allowed


def test_doctor_has_exactly_staff_permissions() -> None:
    assert ROLE_PERMS[Role.DOCTOR] == ROLE_PERMS[Role.STAFF]


def test_actor_can_asks_the_role_mapping() -> None:
    actor = Actor(user_id=1, role=Role.ADMIN)

    assert actor.can(Perm.MANAGE_USERS)
    assert not Actor(user_id=2, role=Role.STAFF).can(Perm.MANAGE_USERS)
