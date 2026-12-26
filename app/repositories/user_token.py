"""Queries for the `user_tokens` table."""

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import joinedload

from app.models import TokenPurpose, UserToken
from app.repositories.base import BaseRepository


class UserTokenRepository(BaseRepository[UserToken]):
    model = UserToken

    async def lock_valid(
        self, token_hash: bytes, purpose: TokenPurpose, now: datetime
    ) -> UserToken | None:
        """Find an unused, unexpired token with its user, and lock both rows.

        The lock makes a link work once even if it is submitted twice at the same
        moment: the second request waits, then finds the token used.
        """
        query = (
            select(UserToken)
            # innerjoin: a token always has a user, and Postgres can't lock rows that
            # come from the optional side of a LEFT JOIN, which is the default here.
            .options(joinedload(UserToken.user, innerjoin=True))
            .where(
                UserToken.token_hash == token_hash,
                UserToken.purpose == purpose,
                UserToken.used_at.is_(None),
                UserToken.expires_at > now,
            )
            .with_for_update()
        )
        return await self.db.scalar(query)

    async def mark_all_used(self, user_id: int, purpose: TokenPurpose, now: datetime) -> None:
        """End every link of this kind that the user still has."""
        await self.db.execute(
            update(UserToken)
            .where(
                UserToken.user_id == user_id,
                UserToken.purpose == purpose,
                UserToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
