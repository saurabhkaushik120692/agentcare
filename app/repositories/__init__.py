"""Queries with eager loading. Never commit and hold no business rules."""

from app.repositories.email_outbox import EmailOutboxRepository
from app.repositories.user import UserRepository
from app.repositories.user_session import SessionRepository

__all__ = ["EmailOutboxRepository", "SessionRepository", "UserRepository"]
