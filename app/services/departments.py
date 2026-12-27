"""Setting up the hospital's departments, for admins."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import NameTaken, NotFound
from app.core.permissions import Perm
from app.models import AuditAction, Department
from app.repositories import DepartmentRepository
from app.schemas.department import DepartmentForm, DepartmentView
from app.services import audit


class DepartmentService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.db = db
        self.ctx = ctx
        self.departments = DepartmentRepository(db)

    async def list_all(self) -> list[DepartmentView]:
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        return [DepartmentView.model_validate(row) for row in await self.departments.list_all()]

    async def get(self, department_id: int) -> DepartmentView:
        """Raises NotFound."""
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        return DepartmentView.model_validate(await self._load(department_id))

    async def create(self, form: DepartmentForm) -> int:
        """Add a department and return its id. Raises NameTaken."""
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        await self._check_name_is_free(form.name)
        department = Department(name=form.name, description=form.description)
        self.departments.add(department)
        await self._flush()
        audit.record(self.db, self.ctx, AuditAction.DEPARTMENT_CREATED, department)
        await self.db.commit()
        return department.id

    async def update(self, department_id: int, form: DepartmentForm) -> None:
        """Change the name and description. Raises NotFound or NameTaken."""
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        department = await self._load(department_id)
        # The fields whose new value differs, such as ["name"].
        changed = [
            field
            for field, value in form.model_dump().items()
            if getattr(department, field) != value
        ]
        if not changed:
            return
        await self._check_name_is_free(form.name, except_id=department_id)
        department.name = form.name
        department.description = form.description
        await self._flush()
        audit.record(
            self.db, self.ctx, AuditAction.DEPARTMENT_CHANGED, department, {"fields": changed}
        )
        await self.db.commit()

    async def set_active(self, department_id: int, active: bool) -> None:
        """Deactivate a department, or bring it back. Raises NotFound.

        Doing it twice is fine: the second time changes nothing and is not audited.
        """
        self.ctx.require(Perm.MANAGE_DEPARTMENTS)
        department = await self._load(department_id)
        if department.is_active == active:
            return
        department.is_active = active
        action = (
            AuditAction.DEPARTMENT_REACTIVATED if active else AuditAction.DEPARTMENT_DEACTIVATED
        )
        audit.record(self.db, self.ctx, action, department)
        await self.db.commit()

    async def _load(self, department_id: int) -> Department:
        department = await self.departments.get(department_id)
        if department is None:
            raise NotFound("We could not find this department.")
        return department

    async def _check_name_is_free(self, name: str, except_id: int | None = None) -> None:
        existing = await self.departments.get_by_name(name)
        if existing is None or existing.id == except_id:
            return
        if existing.is_active:
            raise NameTaken("There is already a department with this name.")
        raise NameTaken("An inactive department has this name. Reactivate that one instead.")

    async def _flush(self) -> None:
        """Send the INSERT or UPDATE now, so that a clash of names shows up here.

        _check_name_is_free has already looked, but another admin may have saved the same
        name since. Only the unique index can catch that.
        """
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise NameTaken() from exc
