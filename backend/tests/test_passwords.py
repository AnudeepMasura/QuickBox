"""Ops passwords: argon2id hashes, never the password itself."""

import secrets

import pytest

from app.security.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    password_problem,
    verify_nothing,
    verify_password,
)

# Fresh synthetic passwords every run.
PASSWORD = secrets.token_urlsafe(18)
OTHER = secrets.token_urlsafe(18)


def test_a_hash_is_argon2id_and_hides_the_password() -> None:
    hashed = hash_password(PASSWORD)

    assert hashed.startswith("$argon2id$")
    assert PASSWORD not in hashed
    assert hash_password(PASSWORD) != hashed  # salted


def test_only_the_right_password_verifies() -> None:
    hashed = hash_password(PASSWORD)

    assert verify_password(hashed, PASSWORD)
    assert not verify_password(hashed, OTHER)
    assert not verify_password(hashed, "")


def test_a_damaged_hash_never_verifies() -> None:
    assert not verify_password("not-a-hash", PASSWORD)
    assert not verify_password("$argon2id$v=19$m=65536,t=3,p=4$broken", PASSWORD)


def test_the_unknown_user_path_spends_a_verify_and_fails() -> None:
    assert verify_nothing(PASSWORD) is False


@pytest.mark.parametrize(
    ("password", "ok"),
    [
        ("x" * MIN_PASSWORD_LENGTH, True),
        ("x" * (MIN_PASSWORD_LENGTH - 1), False),
        ("x" * MAX_PASSWORD_LENGTH, True),
        ("x" * (MAX_PASSWORD_LENGTH + 1), False),
        (" " * MIN_PASSWORD_LENGTH, False),  # blank
    ],
)
def test_the_password_rule(password: str, ok: bool) -> None:
    assert (password_problem(password) is None) is ok
