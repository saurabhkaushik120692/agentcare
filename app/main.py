"""Application entry point. Uvicorn builds the app by calling create_app():

    uv run uvicorn app.main:create_app --factory --reload

Importing this module has no side effects (no settings read, no logging set up), so
tests and tools can import it freely.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging
from app.core.security import PasswordHasher
from app.db.engine import make_engine, make_session_factory
from app.web.errors import register_error_handlers
from app.web.middleware import RequestIdMiddleware
from app.web.routes import (
    appointment_slots,
    auth,
    departments,
    doctors,
    health,
    home,
    my_requests,
    password_reset,
    patients,
    registration,
    request_queue,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure a new FastAPI application.

    Tests can pass their own `settings`; otherwise they come from the environment.
    """
    if settings is None:
        settings = get_settings()
    configure_logging(settings)

    # Creating the engine opens no connection yet, so it is safe to do here. Doing it
    # here (not in lifespan) also means tests that skip lifespan still get an engine.
    engine = make_engine(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # Code before `yield` runs at startup, code after it at shutdown.
        yield
        # Close every pooled connection cleanly, so Postgres doesn't log them as
        # dropped when the server stops.
        await engine.dispose()

    app = FastAPI(title="AgentCare", lifespan=lifespan)
    # app.state is the app's own storage: one engine and one session factory per app,
    # read back in app/web/deps.py.
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.password_hasher = PasswordHasher()
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(registration.router)
    app.include_router(password_reset.router)
    app.include_router(patients.router)
    app.include_router(my_requests.router)
    app.include_router(request_queue.router)
    app.include_router(departments.router)
    app.include_router(doctors.router)
    app.include_router(appointment_slots.router)
    app.include_router(home.router)
    register_error_handlers(app)
    # Starlette runs the middleware added last first. Keep this one last, so the
    # request ID is set before any other middleware or route runs.
    app.add_middleware(RequestIdMiddleware)
    return app
