"""Password hashing and random tokens (ADR 0004).

Argon2 is slow on purpose (tens of milliseconds and many megabytes per hash), so that
an attacker with a stolen copy of `users` can only test a few guesses per second. That
same slowness would freeze the whole server if it ran on the event loop: while one
request hashes, no other request could make progress. So every hash and verify runs
in a worker thread, and the event loop keeps serving other requests meanwhile.
"""

import hashlib
import secrets
from dataclasses import dataclass

from anyio import to_thread
from pwdlib import PasswordHash

# 32 random bytes = 256 bits: far too many values to ever guess or enumerate.
TOKEN_BYTES = 32


def new_token() -> str:
    """Return a new random token, safe to put in a cookie, URL or form field.

    Used for session cookies, CSRF tokens and emailed links. `secrets` reads the
    operating system's cryptographic random source; `random` must never be used here,
    because its output can be predicted from earlier values.
    """
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> bytes:
    """Return the SHA-256 digest (32 bytes) of `token`: the form stored in the database.

    A fast hash is right here, unlike for passwords: a token is already 256 random bits,
    so there is nothing to guess and slowing down guesses protects nothing. Being fast
    and deterministic, the same token always gives the same digest, so the database can
    find the row with an indexed lookup on every request.
    """
    return hashlib.sha256(token.encode()).digest()


def tokens_match(given: str, expected: str) -> bool:
    """Compare two tokens in constant time.

    `given == expected` stops at the first differing character, so the time it takes
    leaks how many leading characters were right. Over many tries an attacker could
    rebuild a token one character at a time. compare_digest always takes the same time.
    """
    return secrets.compare_digest(given.encode(), expected.encode())


@dataclass(frozen=True, slots=True)
class PasswordCheck:
    """The result of checking a password against a stored hash."""

    valid: bool
    # Set only when the password was valid AND the stored hash was made with older or
    # different settings. The caller should save this new hash in place of the old one.
    new_hash: str | None = None


class PasswordHasher:
    """Hashes and checks passwords without blocking the event loop.

    Make one per application (create_app stores it on app.state), not one per request:
    it keeps the dummy hash it computes on first use.
    """

    def __init__(self, password_hash: PasswordHash | None = None) -> None:
        # pwdlib's recommended setup today: Argon2id with the argon2-cffi defaults.
        # Tests pass a cheaper Argon2 so the suite stays fast.
        self._password_hash = password_hash or PasswordHash.recommended()
        # Made on first use (see _get_dummy_hash), so building a hasher is instant.
        self._dummy_hash: str | None = None

    async def hash(self, password: str) -> str:
        """Return an Argon2 hash of `password`, with a fresh random salt each time."""
        return await to_thread.run_sync(self._password_hash.hash, password)

    async def verify(self, password: str, stored_hash: str | None) -> PasswordCheck:
        """Check `password` against `stored_hash`.

        `stored_hash` may be None (no such user, or no password set yet). The check
        still does the full Argon2 work and then reports the password as invalid.

        A stored hash that is not a valid hash at all raises pwdlib's UnknownHashError.
        That means corrupt data, a bug to fix, so it is not hidden as "wrong password".
        """
        if stored_hash is None:
            dummy_hash = await self._get_dummy_hash()
            await to_thread.run_sync(self._password_hash.verify, password, dummy_hash)
            return PasswordCheck(valid=False)

        # verify_and_update checks the password and, if it matches but the hash was
        # made with other settings (say, we raised the memory cost), also returns a
        # hash made with today's settings. Old hashes upgrade on the user's next login.
        valid, new_hash = await to_thread.run_sync(
            self._password_hash.verify_and_update, password, stored_hash
        )
        return PasswordCheck(valid=valid, new_hash=new_hash)

    async def _get_dummy_hash(self) -> str:
        """A real hash of a random password nobody knows, made once and then reused.

        When there is no stored hash to check (unknown email, or a walk-in who has not
        set a password), `verify` checks against this one instead, so that answer takes
        as long as a wrong password for a real account. Otherwise response time would
        reveal which emails have accounts.
        """
        if self._dummy_hash is None:
            self._dummy_hash = await self.hash(secrets.token_urlsafe(32))
        return self._dummy_hash
