"""FastAPI dependencies shared by the routes (used with Depends)."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """Open one database session for this request and close it afterwards.

    It never commits: the service that runs the use case decides when to commit
    (ADR 0007). Closing a session with uncommitted work rolls that work back, so a
    request that fails half way leaves nothing behind.
    """
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session
