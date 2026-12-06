"""Application entry point. Uvicorn loads `app.main:app`."""

from fastapi import FastAPI

from app.web.routes import health


def create_app() -> FastAPI:
    """Build and configure a new FastAPI application."""
    app = FastAPI(title="AgentCare")
    app.include_router(health.router)
    return app


app = create_app()
