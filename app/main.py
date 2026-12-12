"""Application entry point. Uvicorn loads `app.main:app`."""

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging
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
    return app


app = create_app()
