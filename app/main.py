"""Application entry point. Uvicorn loads `app.main:app`."""

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging
from app.web.errors import register_error_handlers
from app.web.middleware import RequestIdMiddleware
from app.web.routes import health


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure a new FastAPI application.

    Tests can pass their own `settings`; otherwise they come from the environment.
    """
    if settings is None:
        settings = get_settings()
    configure_logging(settings)

    app = FastAPI(title="AgentCare")
    app.include_router(health.router)
    register_error_handlers(app)
    # Starlette runs the middleware added last first. Keep this one last, so the
    # request ID is set before any other middleware or route runs.
    app.add_middleware(RequestIdMiddleware)
    return app


app = create_app()
