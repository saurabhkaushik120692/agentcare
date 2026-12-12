"""Health endpoints used by Docker, nginx and uptime monitors.

- /health (liveness): the process is up. Docker restarts the container if it fails.
- /ready (readiness): the app can do real work, which needs the database. A failure
  here means "don't send traffic yet", not "restart me", so a short database outage
  doesn't make Docker restart a healthy web container.
"""

import asyncio
import logging

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ExternalServiceError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

# A readiness probe must answer quickly. Without a limit, an unreachable database
# host can make the connection attempt hang for a minute.
READY_TIMEOUT_SECONDS = 3


@router.get("/health")
async def health() -> dict[str, str]:
    """Report that the process is up."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    """Report whether the database answers a trivial query."""
    engine: AsyncEngine = request.app.state.engine
    try:
        async with asyncio.timeout(READY_TIMEOUT_SECONDS), engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except (OSError, SQLAlchemyError) as exc:  # TimeoutError is an OSError
        logger.warning("Readiness check failed: database unreachable", exc_info=True)
        raise ExternalServiceError("The database is not reachable.") from exc
    return {"status": "ok", "database": "ok"}
