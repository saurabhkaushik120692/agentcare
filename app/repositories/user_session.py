"""Queries for the `user_sessions` table."""

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from app.models import UserSession
from app.repositories.base import BaseRepository


class SessionRepository(BaseRepository[UserSession]):
    model = UserSession

    async def get_with_user(self, token_hash: bytes) -> UserSession | None:
        """Find the session for a cookie's token hash, with its user loaded.

        Runs on every signed-in request. joinedload fetches the session and its user
        in ONE query (a JOIN), using the unique index on token_hash. Without it,
        reading `session.user` would raise, because the relationship is lazy="raise".
        """
        query = (
            select(UserSession)
            .options(joinedload(UserSession.user))
            .where(UserSession.token_hash == token_hash)
        )
        return await self.db.scalar(query)

    async def delete_by_token_hash(self, token_hash: bytes) -> bool:
        """Delete the session with this token hash. Return False if there was none.

        One DELETE statement, without loading the row first: logout only needs the
        row gone. RETURNING id hands back the deleted row's id, or nothing if no row
        matched. A missing row is not an error (logging out twice is harmless).
        """
        deleted_id = await self.db.scalar(
            delete(UserSession)
            .where(UserSession.token_hash == token_hash)
            .returning(UserSession.id)
        )
        return deleted_id is not None

    async def delete_all_for_user(self, user_id: int) -> int:
        """Sign this user out everywhere. Return how many sessions there were."""
        deleted = await self.db.scalars(
            delete(UserSession).where(UserSession.user_id == user_id).returning(UserSession.id)
        )
        return len(deleted.all())
