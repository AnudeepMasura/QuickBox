"""TenantKeyCipher: an evaluator's TMS key, kept so later messages can use it (Phase 15).

The contract sends the key once, with the AWB; the messages that follow carry only the
conversation id. So the key is stored, sealed, and found again by a fingerprint.
"""

import re

import pytest
from pydantic import SecretStr

from app.security.tenant_keys import TenantKeyCipher, UnreadableTenantKeyError

SECRET = SecretStr("synthetic-secret-key-for-tests-0123456789")  # made up
OTHER_SECRET = SecretStr("another-synthetic-secret-key-0123456789")  # made up
TMS_KEY = SecretStr("sk_test_synthetic_tenant_key_one")  # made up
OTHER_TMS_KEY = SecretStr("sk_test_synthetic_tenant_key_two")  # made up


def test_a_sealed_key_opens_to_the_same_key() -> None:
    cipher = TenantKeyCipher(SECRET)

    opened = cipher.open(cipher.seal(TMS_KEY))

    assert opened.get_secret_value() == TMS_KEY.get_secret_value()


def test_the_sealed_form_never_contains_the_key() -> None:
    sealed = TenantKeyCipher(SECRET).seal(TMS_KEY)

    assert TMS_KEY.get_secret_value().encode() not in sealed


def test_sealing_twice_gives_different_bytes() -> None:
    # A fresh nonce each time: equal keys don't look equal at rest.
    cipher = TenantKeyCipher(SECRET)

    assert cipher.seal(TMS_KEY) != cipher.seal(TMS_KEY)


def test_another_secret_key_cannot_open_it() -> None:
    sealed = TenantKeyCipher(SECRET).seal(TMS_KEY)

    with pytest.raises(UnreadableTenantKeyError):
        TenantKeyCipher(OTHER_SECRET).open(sealed)


def test_tampered_bytes_do_not_open() -> None:
    sealed = bytearray(TenantKeyCipher(SECRET).seal(TMS_KEY))
    sealed[-1] ^= 1

    with pytest.raises(UnreadableTenantKeyError):
        TenantKeyCipher(SECRET).open(bytes(sealed))


def test_a_fingerprint_names_one_key_without_revealing_it() -> None:
    cipher = TenantKeyCipher(SECRET)

    fingerprint = cipher.fingerprint(TMS_KEY)

    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint)
    assert fingerprint == cipher.fingerprint(SecretStr(TMS_KEY.get_secret_value()))
    assert fingerprint != cipher.fingerprint(OTHER_TMS_KEY)
    assert TMS_KEY.get_secret_value() not in fingerprint


def test_the_fingerprint_depends_on_the_secret_key() -> None:
    # Without SECRET_KEY nobody can test guessed keys against stored fingerprints.
    assert TenantKeyCipher(SECRET).fingerprint(TMS_KEY) != TenantKeyCipher(
        OTHER_SECRET
    ).fingerprint(TMS_KEY)


def test_the_cipher_never_shows_a_secret_in_its_repr() -> None:
    cipher = TenantKeyCipher(SECRET)

    assert SECRET.get_secret_value() not in repr(cipher)
