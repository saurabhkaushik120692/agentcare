"""Password hashing settings for tests."""

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher


def cheap_argon2(time_cost: int = 1) -> PasswordHash:
    """Argon2 with the smallest allowed costs: same algorithm, a fraction of the time.

    Pass it to PasswordHasher in tests. A different time_cost gives hashes with
    "other settings", for testing the upgrade of old hashes.
    """
    return PasswordHash((Argon2Hasher(time_cost=time_cost, memory_cost=8, parallelism=1),))
