"""Health check endpoint used by Docker, nginx and uptime monitors."""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Report that the process is up. A database check is added later."""
    return {"status": "ok"}
