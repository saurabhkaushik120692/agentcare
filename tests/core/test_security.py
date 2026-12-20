"""Tests for password hashing."""

import pytest
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.security import (
    PasswordCheck,
    PasswordHasher,
    hash_token,
    new_token,
    tokens_match,
)

pytestmark = pytest.mark.anyio


def cheap_argon2(time_cost: int = 1) -> PasswordHash:
    """Argon2 with the smallest allowed costs: same algorithm, a fraction of the time."""
    return PasswordHash((Argon2Hasher(time_cost=time_cost, memory_cost=8, parallelism=1),))


@pytest.fixture
def hasher() -> PasswordHasher:
    return PasswordHasher(cheap_argon2())


async def test_hash_is_argon2id_and_never_the_password(hasher: PasswordHasher) -> None:
    stored = await hasher.hash("correct horse battery staple")

    assert stored.startswith("$argon2id$")
    assert "correct horse battery staple" not in stored


async def test_same_password_gives_a_different_hash_each_time(hasher: PasswordHasher) -> None:
    # A fresh random salt per hash: two users with the same password get different
    # hashes, so cracking one does not reveal the other.
    first = await hasher.hash("same password")
    second = await hasher.hash("same password")

    assert first != second


async def test_right_password_is_valid(hasher: PasswordHasher) -> None:
    stored = await hasher.hash("s3cret-pass")

    assert await hasher.verify("s3cret-pass", stored) == PasswordCheck(valid=True)


async def test_wrong_password_is_invalid(hasher: PasswordHasher) -> None:
    stored = await hasher.hash("s3cret-pass")

    assert await hasher.verify("S3cret-pass", stored) == PasswordCheck(valid=False)


async def test_no_stored_hash_is_invalid(hasher: PasswordHasher) -> None:
    # Unknown email or a walk-in with no password yet: always invalid, never an error.
    assert await hasher.verify("anything", None) == PasswordCheck(valid=False)


async def test_a_hash_with_old_settings_is_upgraded_on_a_valid_login() -> None:
    old = PasswordHasher(cheap_argon2(time_cost=1))
    current = PasswordHasher(cheap_argon2(time_cost=2))
    stored = await old.hash("s3cret-pass")

    check = await current.verify("s3cret-pass", stored)

    assert check.valid
    assert check.new_hash is not None
    assert "t=2" in check.new_hash
    assert await current.verify("s3cret-pass", check.new_hash) == PasswordCheck(valid=True)


async def test_a_wrong_password_never_gets_an_upgraded_hash() -> None:
    old = PasswordHasher(cheap_argon2(time_cost=1))
    current = PasswordHasher(cheap_argon2(time_cost=2))
    stored = await old.hash("s3cret-pass")

    assert await current.verify("wrong", stored) == PasswordCheck(valid=False)


async def test_a_corrupt_stored_hash_is_an_error_not_a_wrong_password(
    hasher: PasswordHasher,
) -> None:
    with pytest.raises(UnknownHashError):
        await hasher.verify("anything", "not-a-hash")


def test_default_hasher_is_argon2id() -> None:
    # Builds the real, slow setup once to check what production uses.
    hasher = PasswordHasher()

    assert hasher._dummy_hash.startswith("$argon2id$")  # pyright: ignore[reportPrivateUsage]


def test_new_token_is_random_and_url_safe() -> None:
    tokens = {new_token() for _ in range(100)}

    assert len(tokens) == 100
    # 32 bytes in URL-safe base64 is 43 characters, using only A-Z a-z 0-9 - _
    assert all(len(token) == 43 for token in tokens)
    assert all(token.replace("-", "").replace("_", "").isalnum() for token in tokens)


def test_hash_token_is_32_bytes_and_repeatable() -> None:
    # 32 bytes is what the token_hash CHECK constraint in user_sessions requires.
    token = new_token()

    assert len(hash_token(token)) == 32
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != hash_token(new_token())


def test_tokens_match_only_when_equal() -> None:
    token = new_token()

    assert tokens_match(token, token)
    assert not tokens_match(token, new_token())
    assert not tokens_match("", token)
