"""The hospital's list of doctors, for admins."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import DepartmentUnavailable, NameTaken, NotFound
from app.core.permissions import Perm
from app.models import AuditAction, Department, Doctor
from app.repositories import DepartmentRepository, DoctorRepository
from app.schemas.department import DepartmentView
from app.schemas.doctor import DoctorForm, DoctorView
from app.services import audit


class DoctorService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.db = db
        self.ctx = ctx
        self.doctors = DoctorRepository(db)
        self.departments = DepartmentRepository(db)

    async def list_all(self) -> list[DoctorView]:
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        return [DoctorView.model_validate(row) for row in await self.doctors.list_all()]

    async def get(self, doctor_id: int) -> DoctorView:
        """Raises NotFound."""
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        return DoctorView.model_validate(await self._load(doctor_id))

    async def department_choices(self, current_id: int | None = None) -> list[DepartmentView]:
        """The departments to offer: the active ones, and the doctor's current one.

        Without the current one, opening the form of a doctor in an inactive department
        would show "Choose...", and fixing a typo in their name would mean moving them.
        """
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        return [
            DepartmentView.model_validate(row)
            for row in await self.departments.list_all()
            if row.is_active or row.id == current_id
        ]

    async def create(self, form: DoctorForm) -> int:
        """Add a doctor and return their id. Raises DepartmentUnavailable or NameTaken."""
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        department = await self._load_active_department(form.department_id)
        await self._check_name_is_free(form)
        doctor = Doctor(full_name=form.full_name, department=department)
        self.doctors.add(doctor)
        await self._flush()
        audit.record(self.db, self.ctx, AuditAction.DOCTOR_CREATED, doctor)
        await self.db.commit()
        return doctor.id

    async def update(self, doctor_id: int, form: DoctorForm) -> None:
        """Change the name or move to another department.

        Raises NotFound, DepartmentUnavailable or NameTaken.
        """
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        doctor = await self._load(doctor_id)
        # The fields whose new value differs, such as ["department_id"].
        changed = [
            field for field, value in form.model_dump().items() if getattr(doctor, field) != value
        ]
        if not changed:
            return
        department = doctor.department
        if form.department_id != department.id:
            department = await self._load_active_department(form.department_id)
        await self._check_name_is_free(form, except_id=doctor_id)
        doctor.full_name = form.full_name
        # Set the object, not department_id: SQLAlchemy then updates the id as well. The
        # other way round, doctor.department would keep pointing at the old department.
        doctor.department = department
        await self._flush()
        audit.record(self.db, self.ctx, AuditAction.DOCTOR_CHANGED, doctor, {"fields": changed})
        await self.db.commit()

    async def set_active(self, doctor_id: int, active: bool) -> None:
        """Deactivate a doctor, or bring them back. Raises NotFound.

        Doing it twice is fine: the second time changes nothing and is not audited.
        """
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        doctor = await self._load(doctor_id)
        if doctor.is_active == active:
            return
        doctor.is_active = active
        action = AuditAction.DOCTOR_REACTIVATED if active else AuditAction.DOCTOR_DEACTIVATED
        audit.record(self.db, self.ctx, action, doctor)
        await self.db.commit()

    async def _load(self, doctor_id: int) -> Doctor:
        doctor = await self.doctors.get_with_department(doctor_id)
        if doctor is None:
            raise NotFound("We could not find this doctor.")
        return doctor

    async def _load_active_department(self, department_id: int) -> Department:
        department = await self.departments.get(department_id)
        # The form offers only active ones, but this one may have been deactivated since
        # the page was opened, and a hand-made request can send any id.
        if department is None or not department.is_active:
            raise DepartmentUnavailable()
        return department

    async def _check_name_is_free(self, form: DoctorForm, except_id: int | None = None) -> None:
        existing = await self.doctors.get_by_name(form.department_id, form.full_name)
        if existing is None or existing.id == except_id:
            return
        if existing.is_active:
            raise NameTaken("This department already has a doctor with this name.")
        raise NameTaken(
            "An inactive doctor in this department has this name. Reactivate them instead."
        )

    async def _flush(self) -> None:
        """Send the INSERT or UPDATE now, so that a clash of names shows up here.

        As in DepartmentService: only the unique index catches a double click, or two
        admins saving at the same moment.
        """
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise NameTaken() from exc
