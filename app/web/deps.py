"""FastAPI dependencies shared by the routes (used with Depends).

This module is the composition root: the one place that knows how to build services
from app-wide objects (settings, password hasher, database session) and from the
request (cookie, request ID). Routes ask for what they need with Depends(); services
receive plain objects and never import FastAPI.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.context import Actor, RequestContext
from app.core.errors import NotAuthenticated, PermissionDenied
from app.core.logging_config import request_id_var
from app.core.permissions import Perm, has_perm
from app.core.security import PasswordHasher, tokens_match
from app.schemas.auth import CurrentSession
from app.services.appointment_slots import AppointmentSlotService
from app.services.auth import AuthService
from app.services.care_requests import CareRequestService
from app.services.departments import DepartmentService
from app.services.doctors import DoctorService
from app.services.password_reset import PasswordResetService
from app.services.patients import PatientService
from app.services.registration import RegistrationService
from app.services.request_queue import RequestQueueService

# The form field (and, for fetch()/HTMX calls, the header) carrying the CSRF token.
CSRF_FIELD = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"

# An id in a page's address. The upper limit is the largest Postgres bigint: a larger
# number can't be anything's id, and asyncpg would refuse to send it.
RowId = Annotated[int, Path(ge=1, le=2**63 - 1)]


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """Open one database session for this request and close it afterwards.

    It never commits: the service that runs the use case decides when to commit
    (ADR 0007). Closing a session with uncommitted work rolls that work back, so a
    request that fails half way leaves nothing behind.
    """
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_app_settings(request: Request) -> Settings:
    """The settings this app was created with (tests create apps with their own)."""
    settings: Settings = request.app.state.settings
    return settings


def get_password_hasher(request: Request) -> PasswordHasher:
    hasher: PasswordHasher = request.app.state.password_hasher
    return hasher


# Annotated[Type, Depends(fn)] names a dependency once, so routes and other
# dependencies can write `db: DbSession` instead of repeating `= Depends(get_db)`.
DbSession = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


def get_auth_service(
    db: DbSession,
    settings: AppSettings,
    hasher: Annotated[PasswordHasher, Depends(get_password_hasher)],
) -> AuthService:
    return AuthService(db, hasher, settings)


async def get_current_session(
    request: Request,
    settings: AppSettings,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentSession | None:
    """Who is signed in, from the session cookie. None if nobody is.

    FastAPI runs each dependency once per request and reuses the result, so the
    session is looked up once even if several dependencies ask for it.
    """
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    return await auth.resolve(token)


MaybeSession = Annotated[CurrentSession | None, Depends(get_current_session)]


def get_ctx(current: MaybeSession) -> RequestContext:
    """The RequestContext handed to services: actor (or None) and request ID."""
    actor = Actor(user_id=current.user_id, role=current.role) if current else None
    return RequestContext(actor=actor, request_id=request_id_var.get())


def get_registration_service(
    db: DbSession,
    ctx: Annotated[RequestContext, Depends(get_ctx)],
    hasher: Annotated[PasswordHasher, Depends(get_password_hasher)],
) -> RegistrationService:
    return RegistrationService(db, ctx, hasher)


def get_password_reset_service(
    db: DbSession,
    ctx: Annotated[RequestContext, Depends(get_ctx)],
    hasher: Annotated[PasswordHasher, Depends(get_password_hasher)],
) -> PasswordResetService:
    return PasswordResetService(db, ctx, hasher)


def get_patient_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)]
) -> PatientService:
    return PatientService(db, ctx)


def get_care_request_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)]
) -> CareRequestService:
    return CareRequestService(db, ctx)


def get_request_queue_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)]
) -> RequestQueueService:
    return RequestQueueService(db, ctx)


def get_department_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)]
) -> DepartmentService:
    return DepartmentService(db, ctx)


def get_doctor_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)]
) -> DoctorService:
    return DoctorService(db, ctx)


def get_appointment_slot_service(
    db: DbSession, ctx: Annotated[RequestContext, Depends(get_ctx)], settings: AppSettings
) -> AppointmentSlotService:
    return AppointmentSlotService(db, ctx, settings.clinic_time_zone)


def require_user(current: MaybeSession) -> CurrentSession:
    """Any signed-in user. Raises NotAuthenticated (browsers go to the login page)."""
    if current is None:
        raise NotAuthenticated()
    return current


SignedIn = Annotated[CurrentSession, Depends(require_user)]


def require_perm(perm: Perm) -> Callable[[CurrentSession], Awaitable[CurrentSession]]:
    """Build a dependency that lets only users whose role has `perm` through.

    A function that returns a function: `require_perm(Perm.MANAGE_USERS)` runs once,
    when the route is defined, and returns `check`. FastAPI then calls `check` on
    every request. `check` still "remembers" `perm` after require_perm has returned:
    an inner function keeps the variables of the function that made it (a closure).

        @router.get("/admin/users")
        async def list_users(current: Annotated[CurrentSession,
                                                Depends(require_perm(Perm.MANAGE_USERS))]):
    """

    async def check(current: SignedIn) -> CurrentSession:
        if not has_perm(current.role, perm):
            raise PermissionDenied()
        return current

    return check


async def verify_csrf(request: Request, current: SignedIn) -> None:
    """Reject a state-changing request whose CSRF token doesn't match the session's.

    A forged form on another site can make the browser send our cookie, but it cannot
    read our pages, so it cannot know this token. Put it on every POST route:
    `dependencies=[Depends(verify_csrf)]`.
    """
    submitted = request.headers.get(CSRF_HEADER)
    if submitted is None:
        # Reading the form here is fine: Starlette caches it, so the route's own
        # Form(...) parameters read the same parsed body again.
        form = await request.form()
        value = form.get(CSRF_FIELD)
        submitted = value if isinstance(value, str) else None
    if submitted is None or not tokens_match(submitted, current.csrf_token):
        raise PermissionDenied("Your form has expired. Please reload the page and try again.")
