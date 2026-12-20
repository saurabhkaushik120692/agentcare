"""The `user_sessions` table: one row per signed-in browser (ADR 0004)."""

from datetime import datetime
from ipaddress import IPv4Address, IPv6Address

from sqlalchemy import CheckConstraint, ForeignKey, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IntFK, IntPK
from app.models.user import User

# The longest browser description we keep. Browsers send 100-300 characters; a
# client can send far more, so the login code cuts it to this length first.
USER_AGENT_MAX_LENGTH = 512


class UserSession(Base):
    """A server-side login session.

    The browser's cookie holds a random 32-byte token. We store only its SHA-256
    hash, so a copy of this table (a leaked backup, say) contains no working cookies.
    Logging out deletes the row; deactivating a user deletes all of theirs.
    """

    __tablename__ = "user_sessions"
    __table_args__ = (
        # SHA-256 is always exactly 32 bytes. Anything else is a bug in our code
        # (hashing the wrong thing, storing the raw token), caught at INSERT time.
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
    )

    id: Mapped[IntPK]
    # ondelete="CASCADE": if a user row is ever deleted, Postgres deletes their
    # sessions too. We deactivate users rather than delete them, so this is a safety
    # net (and saves work when a test or dev script deletes a user).
    # index=True: "log this user out everywhere" finds their rows without a scan.
    user_id: Mapped[IntFK] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # BYTEA. unique=True also creates the index used on every request to find the
    # session from the cookie.
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    # Sent back in every form and checked on every POST (CSRF synchronizer token).
    # Stored as-is: it is in every page's HTML anyway, and is useless without the cookie.
    csrf_token: Mapped[str]
    # INET: Postgres checks it is a real IPv4/IPv6 address. The asyncpg driver turns
    # it into Python's ipaddress objects, e.g. IPv4Address("203.0.113.7"), and back.
    # None when the client address is unknown (some test clients don't report one).
    ip_address: Mapped[IPv4Address | IPv6Address | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(String(USER_AGENT_MAX_LENGTH))
    # Absolute expiry. Indexed so the cleanup job can delete expired rows quickly.
    expires_at: Mapped[datetime] = mapped_column(index=True)
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # No updated_at (no TimestampMixin): the only column that changes is
    # last_seen_at, which already says when the row last changed.
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # Lets a query load the user together with the session:
    #   select(UserSession).options(joinedload(UserSession.user))
    # lazy="raise": reading session.user without loading it first is an error,
    # never a hidden extra query (ADR 0002).
    user: Mapped[User] = relationship(lazy="raise")

    def __repr__(self) -> str:
        return f"<UserSession id={self.id} user_id={self.user_id}>"
