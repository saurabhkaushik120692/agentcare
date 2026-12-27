"""Tests for DoctorService."""

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import DepartmentUnavailable, NameTaken, NotFound, PermissionDenied
from app.db.engine import make_session_factory
from app.models import AuditAction, AuditEvent, Department, Doctor, Role, User
from app.schemas.doctor import DoctorForm
from app.services.doctors import DoctorService
from tests.support.factories import make_department, make_user

pytestmark = pytest.mark.anyio

NAME = "Dr. Meera Nair"


@pytest.fixture
async def service(db_session: AsyncSession) -> DoctorService:
    admin = make_user("admin@example.com", role=Role.ADMIN)
    db_session.add(admin)
    await db_session.commit()
    return DoctorService(db_session, RequestContext(Actor(admin.id, Role.ADMIN)))


@pytest.fixture
async def cardiology(db_session: AsyncSession) -> Department:
    return await add_department(db_session, "Cardiology")


async def add_department(db: AsyncSession, name: str, **overrides: object) -> Department:
    department = make_department(name, **overrides)
    db.add(department)
    await db.commit()
    return department


async def events(db: AsyncSession) -> Sequence[AuditEvent]:
    return (await db.scalars(select(AuditEvent).order_by(AuditEvent.id))).all()


def form(department: Department, full_name: str = NAME) -> DoctorForm:
    return DoctorForm(full_name=full_name, department_id=department.id)


# --- The form ---


def test_the_form_reads_what_a_browser_sends() -> None:
    sent = {"full_name": " Dr.  Meera Nair ", "department_id": "3"}

    assert DoctorForm.model_validate(sent) == DoctorForm(full_name=NAME, department_id=3)


@pytest.mark.parametrize("department_id", ["", "x", "0", "-1", str(2**63)])
def test_the_form_refuses_a_bad_department(department_id: str) -> None:
    with pytest.raises(ValidationError):
        DoctorForm.model_validate({"full_name": NAME, "department_id": department_id})


# --- Who may ---


@pytest.mark.parametrize("role", [None, Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_only_admins_may_do_anything(
    db_session: AsyncSession, cardiology: Department, role: Role | None
) -> None:
    service = DoctorService(db_session, RequestContext(Actor(1, role) if role else None))

    with pytest.raises(PermissionDenied):
        await service.list_all()
    with pytest.raises(PermissionDenied):
        await service.get(1)
    with pytest.raises(PermissionDenied):
        await service.department_choices()
    with pytest.raises(PermissionDenied):
        await service.create(form(cardiology))
    with pytest.raises(PermissionDenied):
        await service.update(1, form(cardiology))
    with pytest.raises(PermissionDenied):
        await service.set_active(1, False)


# --- Add ---


async def test_create_saves_and_audits(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    doctor_id = await service.create(form(cardiology))

    doctor = await service.get(doctor_id)
    assert (doctor.full_name, doctor.department.name) == (NAME, "Cardiology")
    assert doctor.is_active
    [event] = await events(db_session)
    assert event.action == AuditAction.DOCTOR_CREATED
    assert (event.entity_type, event.entity_id) == ("doctors", doctor_id)


async def test_create_needs_an_active_department(
    db_session: AsyncSession, service: DoctorService
) -> None:
    closed = await add_department(db_session, "Dermatology", is_active=False)

    with pytest.raises(DepartmentUnavailable):
        await service.create(form(closed))
    with pytest.raises(DepartmentUnavailable):
        await service.create(DoctorForm(full_name=NAME, department_id=999_999))


async def test_a_name_can_be_used_once_per_department(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    doctor_id = await service.create(form(cardiology))
    await service.create(form(await add_department(db_session, "Dermatology")))

    with pytest.raises(NameTaken, match="already has a doctor"):
        await service.create(form(cardiology, NAME.upper()))
    await service.set_active(doctor_id, False)
    with pytest.raises(NameTaken, match="Reactivate"):
        await service.create(form(cardiology))


# --- Change ---


async def test_move_to_another_department(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    doctor_id = await service.create(form(cardiology))
    dermatology = await add_department(db_session, "Dermatology")

    await service.update(doctor_id, form(dermatology))

    assert (await service.get(doctor_id)).department.name == "Dermatology"
    # The column too, not only the object in memory.
    query = select(Doctor.department_id).where(Doctor.id == doctor_id)
    assert await db_session.scalar(query) == dermatology.id
    event = (await events(db_session))[-1]
    assert event.action == AuditAction.DOCTOR_CHANGED
    assert event.details == {"fields": ["department_id"]}


async def test_move_is_refused_if_the_name_is_taken_there(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    dermatology = await add_department(db_session, "Dermatology")
    await service.create(form(dermatology))
    doctor_id = await service.create(form(cardiology))

    with pytest.raises(NameTaken):
        await service.update(doctor_id, form(dermatology))


async def test_a_doctor_in_an_inactive_department_can_be_renamed_but_nobody_can_join(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    doctor_id = await service.create(form(cardiology))
    other_id = await service.create(form(await add_department(db_session, "Dermatology")))
    cardiology.is_active = False
    await db_session.commit()

    await service.update(doctor_id, form(cardiology, "Dr. Meera Iyer"))

    assert (await service.get(doctor_id)).full_name == "Dr. Meera Iyer"
    with pytest.raises(DepartmentUnavailable):
        await service.update(other_id, form(cardiology))


async def test_saving_without_changes_is_not_audited(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    await service.update(await service.create(form(cardiology)), form(cardiology))

    assert len(await events(db_session)) == 1  # only the creation


async def test_department_choices_are_the_active_ones_and_the_current_one(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    closed = await add_department(db_session, "Dermatology", is_active=False)

    assert [d.name for d in await service.department_choices()] == ["Cardiology"]
    assert [d.name for d in await service.department_choices(closed.id)] == [
        "Cardiology",
        "Dermatology",
    ]


async def test_deactivate_and_reactivate(
    db_session: AsyncSession, service: DoctorService, cardiology: Department
) -> None:
    doctor_id = await service.create(form(cardiology))

    await service.set_active(doctor_id, False)
    await service.set_active(doctor_id, False)  # a double click
    assert not (await service.get(doctor_id)).is_active
    await service.set_active(doctor_id, True)
    assert (await service.get(doctor_id)).is_active

    assert [event.action for event in await events(db_session)] == [
        AuditAction.DOCTOR_CREATED,
        AuditAction.DOCTOR_DEACTIVATED,
        AuditAction.DOCTOR_REACTIVATED,
    ]


async def test_unknown_doctor(service: DoctorService, cardiology: Department) -> None:
    with pytest.raises(NotFound):
        await service.get(999_999)
    with pytest.raises(NotFound):
        await service.update(999_999, form(cardiology))
    with pytest.raises(NotFound):
        await service.set_active(999_999, False)


# --- A double click ---


@pytest.fixture
async def committed(db_engine: AsyncEngine) -> AsyncIterator[tuple[Actor, Department]]:
    """Really committed rows: two connections can't share the rolled-back db_session."""
    async with make_session_factory(db_engine)() as session:
        admin = make_user("double-click@example.com", role=Role.ADMIN)
        department = make_department("Cardiology")
        session.add_all([admin, department])
        await session.commit()
        yield Actor(admin.id, Role.ADMIN), department
        for model in (AuditEvent, Doctor, Department, User):
            await session.execute(delete(model))
        await session.commit()


async def test_a_double_click_adds_one_doctor(
    db_engine: AsyncEngine, committed: tuple[Actor, Department]
) -> None:
    actor, department = committed
    ctx = RequestContext(actor)
    async with make_session_factory(db_engine)() as one, make_session_factory(db_engine)() as two:
        # The first request has sent its INSERT but not committed yet.
        one.add(Doctor(full_name=NAME, department_id=department.id))
        await one.flush()
        second = asyncio.create_task(DoctorService(two, ctx).create(form(department)))
        await asyncio.sleep(0.2)
        assert not second.done()
        await one.commit()

        with pytest.raises(NameTaken):
            await second
