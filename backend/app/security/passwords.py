"""Ops-user passwords: argon2id (RFC 9106) through argon2-cffi.

argon2-cffi's defaults are RFC 9106's low-memory profile (argon2id, 3 passes,
64 MiB, 4 lanes): tens of milliseconds for a sign-in, ruinous for a guesser with
a stolen table. Only the encoded hash (salt and parameters included) is stored.
These calls are CPU-bound: async code runs them in a worker thread.
"""

from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# NIST SP 800-63B asks for at least 8; a desk account sees customer data, so 12.
MIN_PASSWORD_LENGTH = 12
# argon2 takes any length; the cap only bounds the work one request can ask for.
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        # A wrong password, or a hash that is not argon2: never a match.
        return False


def needs_rehash(hashed: str) -> bool:
    """True when the hash was made with weaker parameters than today's."""
    return _hasher.check_needs_rehash(hashed)


@cache
def _decoy_hash() -> str:
    return _hasher.hash("no such ops user")


def verify_nothing(password: str) -> bool:
    """For an unknown username: spend one verify, so the answer takes as long as
    for a real one and the timing does not tell which usernames exist."""
    verify_password(_decoy_hash(), password)
    return False


def password_problem(password: str) -> str | None:
    """Why `password` is not acceptable for a new account, or None. Never quotes it."""
    if not password.strip():
        return "the password is blank"
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"the password needs at least {MIN_PASSWORD_LENGTH} characters"
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"the password may have at most {MAX_PASSWORD_LENGTH} characters"
    return None
