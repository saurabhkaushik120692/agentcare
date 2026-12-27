"""Tests for DepartmentService."""

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import NameTaken, NotFound, PermissionDenied
from app.db.engine import make_session_factory
from app.models import AuditAction, AuditEvent, Department, Role, User
from app.schemas.department import DepartmentForm
from app.services.departments import DepartmentService
from tests.support.factories import make_department, make_user

pytestmark = pytest.mark.anyio

CARDIOLOGY = DepartmentForm(name="Cardiology", description="Heart")


@pytest.fixture
async def service(db_session: AsyncSession) -> DepartmentService:
    admin = make_user("admin@example.com", role=Role.ADMIN)
    db_session.add(admin)
    await db_session.commit()
    return DepartmentService(db_session, RequestContext(Actor(admin.id, Role.ADMIN)))


async def events(db: AsyncSession) -> Sequence[AuditEvent]:
    return (await db.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()


# --- The form ---


def test_the_form_tidies_what_was_typed() -> None:
    form = DepartmentForm(name="  Ear,  Nose\tand Throat ", description="   ")

    assert form.name == "Ear, Nose and Throat"
    assert form.description is None


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "Cardio\0logy"])
def test_the_form_refuses_a_bad_name(name: str) -> None:
    with pytest.raises(ValidationError):
        DepartmentForm(name=name)


# --- Who may ---


@pytest.mark.parametrize("role", [None, Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_only_admins_may_do_anything(db_session: AsyncSession, role: Role | None) -> None:
    service = DepartmentService(db_session, RequestContext(Actor(1, role) if role else None))

    with pytest.raises(PermissionDenied):
        await service.list_all()
    with pytest.raises(PermissionDenied):
        await service.get(1)
    with pytest.raises(PermissionDenied):
        await service.create(CARDIOLOGY)
    with pytest.raises(PermissionDenied):
        await service.update(1, CARDIOLOGY)
    with pytest.raises(PermissionDenied):
        await service.set_active(1, False)


# --- Add ---


async def test_create_saves_and_audits(
    db_session: AsyncSession, service: DepartmentService
) -> None:
    department_id = await service.create(CARDIOLOGY)

    department = await service.get(department_id)
    assert (department.name, department.description) == ("Cardiology", "Heart")
    assert department.is_active
    [event] = await events(db_session)
    assert event.action == AuditAction.DEPARTMENT_CREATED
    assert (event.entity_type, event.entity_id) == ("departments", department_id)


async def test_create_refuses_a_name_in_use(service: DepartmentService) -> None:
    await service.create(CARDIOLOGY)

    with pytest.raises(NameTaken, match="already a department"):
        await service.create(DepartmentForm(name="cardiology"))


async def test_create_points_to_an_inactive_department_with_the_name(
    service: DepartmentService,
) -> None:
    await service.set_active(await service.create(CARDIOLOGY), False)

    with pytest.raises(NameTaken, match="Reactivate"):
        await service.create(CARDIOLOGY)


# --- Change ---


async def test_update_audits_only_the_changed_fields(
    db_session: AsyncSession, service: DepartmentService
) -> None:
    department_id = await service.create(CARDIOLOGY)

    await service.update(department_id, DepartmentForm(name="Cardiology", description="Hearts"))

    assert (await service.get(department_id)).description == "Hearts"
    event = (await events(db_session))[-1]
    assert event.action == AuditAction.DEPARTMENT_CHANGED
    assert event.details == {"fields": ["description"]}


async def test_update_may_change_the_case_of_its_own_name(service: DepartmentService) -> None:
    department_id = await service.create(CARDIOLOGY)

    await service.update(department_id, DepartmentForm(name="CARDIOLOGY"))

    assert (await service.get(department_id)).name == "CARDIOLOGY"


async def test_update_refuses_another_departments_name(service: DepartmentService) -> None:
    await service.create(CARDIOLOGY)
    other_id = await service.create(DepartmentForm(name="Dermatology"))

    with pytest.raises(NameTaken):
        await service.update(other_id, CARDIOLOGY)


async def test_saving_without_changes_is_not_audited(
    db_session: AsyncSession, service: DepartmentService
) -> None:
    await service.update(await service.create(CARDIOLOGY), CARDIOLOGY)

    assert len(await events(db_session)) == 1  # only the creation


async def test_deactivate_and_reactivate(
    db_session: AsyncSession, service: DepartmentService
) -> None:
    department_id = await service.create(CARDIOLOGY)

    await service.set_active(department_id, False)
    await service.set_active(department_id, False)  # a double click
    assert not (await service.get(department_id)).is_active
    await service.set_active(department_id, True)
    assert (await service.get(department_id)).is_active

    assert [event.action for event in await events(db_session)] == [
        AuditAction.DEPARTMENT_CREATED,
        AuditAction.DEPARTMENT_DEACTIVATED,
        AuditAction.DEPARTMENT_REACTIVATED,
    ]


async def test_unknown_department(service: DepartmentService) -> None:
    with pytest.raises(NotFound):
        await service.get(999_999)
    with pytest.raises(NotFound):
        await service.update(999_999, CARDIOLOGY)
    with pytest.raises(NotFound):
        await service.set_active(999_999, False)


# --- Two admins at the same moment ---


@pytest.fixture
async def committed_admin(db_engine: AsyncEngine) -> AsyncIterator[Actor]:
    """A really committed admin: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        admin = make_user("two-admins@example.com", role=Role.ADMIN)
        session.add(admin)
        await session.commit()
        yield Actor(admin.id, Role.ADMIN)
        for model in (AuditEvent, Department, User):
            await session.execute(delete(model))
        await session.commit()


async def test_the_same_new_name_twice_at_once(
    db_engine: AsyncEngine, committed_admin: Actor
) -> None:
    ctx = RequestContext(committed_admin)
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        # The first admin has sent the INSERT but not committed yet, so the second one's
        # look at the names finds nothing. Their own INSERT then waits for the first.
        one.add(make_department("Cardiology"))
        await one.flush()
        second = asyncio.create_task(DepartmentService(two, ctx).create(CARDIOLOGY))
        await asyncio.sleep(0.2)
        assert not second.done()
        await one.commit()

        with pytest.raises(NameTaken):
            await second
