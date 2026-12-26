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
        query = (
            select(User)
            .where(func.lower(User.email) == func.lower(email))
            .with_for_update()
            .execution_options(populate_existing=True)  # see lock()
        )
        return await self.db.scalar(query)

    async def lock(self, user_id: int) -> User | None:
        """Load a user and lock their row until we commit.

        The user's row is the lock for everything about their account: whoever changes
        the password, the email or the activation links takes this lock first. One lock,
        always taken first, also means two requests can never each hold what the other
        is waiting for (a deadlock).

        populate_existing: if this session loaded the user earlier, overwrite those old
        values with what is in the database now that the lock is ours.
        """
        return await self.db.get(User, user_id, with_for_update=True, populate_existing=True)
