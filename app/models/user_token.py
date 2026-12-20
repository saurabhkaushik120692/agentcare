"""The `user_tokens` table: one-time links sent by email (ADR 0005)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK, enum_column
from app.models.user import User


class TokenPurpose(StrEnum):
    """What a one-time link is for. A token only works for its own purpose."""

    ACTIVATION = "activation"  # walk-in patient sets their first password
    PASSWORD_RESET = "password_reset"
    EMAIL_VERIFICATION = "email_verification"


class UserToken(Base):
    """A single-use, expiring token, emailed to the user as part of a link.

    As with sessions, only the SHA-256 hash of the token is stored. `used_at` makes
    it single-use: the service sets it when the link is used, and refuses tokens
    that already have it.
    """

    __tablename__ = "user_tokens"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        # "Cancel this user's older reset links" looks rows up by both columns.
        Index("ix_user_tokens_user_id_purpose", "user_id", "purpose"),
    )

    id: Mapped[IntPK]
    user_id: Mapped[IntFK] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[TokenPurpose] = mapped_column(enum_column(TokenPurpose, "purpose"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    user: Mapped[User] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<UserToken id={self.id} user_id={self.user_id} purpose={self.purpose}>"
