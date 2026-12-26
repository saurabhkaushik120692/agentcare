"""Queries for the `user_tokens` table."""

from app.models import UserToken
from app.repositories.base import BaseRepository


class UserTokenRepository(BaseRepository[UserToken]):
    model = UserToken
