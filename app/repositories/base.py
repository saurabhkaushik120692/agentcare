"""BaseRepository: the few operations every repository shares (ADR 0007).

A repository is the only place that builds queries. Services ask it for objects in
plain words (`users.get_by_email(...)`) and never write SQL themselves, so a query is
written once and tested once, and its eager loading is never forgotten.

Repositories never commit. The service running a use case calls `commit()` once at the
end, so everything the use case changed is saved together or not at all.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base


class BaseRepository[ModelT: Base]:
    """Shared operations for one model class.

    `class BaseRepository[ModelT: Base]` is Python 3.12+ generic syntax: ModelT is a
    type parameter that must be a Base subclass. `UserRepository(BaseRepository[User])`
    fixes it to User, so `get()` is typed as returning `User | None` there.
    """

    # Each subclass sets the model class it works with, e.g. `model = User`.
    model: type[ModelT]

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, id: int) -> ModelT | None:
        """Return the row with this primary key, or None.

        Relationships are not loaded (they are lazy="raise"). A query that needs them
        belongs in the subclass, with the right loader option.
        """
        return await self.db.get(self.model, id)

    def add(self, obj: ModelT) -> None:
        """Track a new object. It is INSERTed at the next flush or commit."""
        self.db.add(obj)
