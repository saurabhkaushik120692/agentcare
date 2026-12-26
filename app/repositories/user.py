"""Queries for the `users` table."""

from sqlalchemy import func, select

from app.models import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        """Find a user by email, ignoring case: "Ana@X.com" finds "ana@x.com".

        lower() on both sides, in Postgres, so the comparison matches the unique index
        on lower(email) exactly, and Postgres can use that index instead of a scan.
        (Python's str.lower() and Postgres lower() can differ for rare characters.)
        """
        query = select(User).where(func.lower(User.email) == func.lower(email))
        return await self.db.scalar(query)

    async def lock_by_email(self, email: str) -> User | None:
        """Like get_by_email, but nobody else can change the row until we commit.

        For "look, then decide, then write": a second request for the same user waits
        here, and then sees what the first one saved.
        """
        query = select(User).where(func.lower(User.email) == func.lower(email)).with_for_update()
        return await self.db.scalar(query)
