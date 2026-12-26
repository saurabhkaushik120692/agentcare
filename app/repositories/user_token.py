"""Queries for the `user_tokens` table."""

from datetime import datetime

from sqlalchemy import select, update

from app.models import TokenPurpose, UserToken
from app.repositories.base import BaseRepository


class UserTokenRepository(BaseRepository[UserToken]):
    model = UserToken

    async def get_valid(
        self, token_hash: bytes, purpose: TokenPurpose, now: datetime
    ) -> UserToken | None:
        """Find a token that is unused, not expired and made for this purpose."""
        query = select(UserToken).where(
            UserToken.token_hash == token_hash,
            UserToken.purpose == purpose,
            UserToken.used_at.is_(None),
            UserToken.expires_at > now,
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
