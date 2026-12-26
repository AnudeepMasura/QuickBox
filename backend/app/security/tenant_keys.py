"""An evaluator's TMS key, kept server-side for the rest of its conversation (Phase 15).

The evaluator contract (docs/13-evaluator-api.md) sends the tenant's TMS key once, when a
conversation starts; later messages carry only the conversation id, yet their TMS reads
and writes must use that tenant's key. So the key is stored, and stored sealed:

- `seal` / `open`: AES-256-GCM from the `cryptography` library (never hand-rolled), a
  fresh random 96-bit nonce each time. A row read without SECRET_KEY is useless, and a
  changed byte fails the GCM tag.
- `fingerprint`: an HMAC of the key, the unique name of one tenant row. Keyed, so
  stored fingerprints can't be used to test guessed keys.

Both keys are derived from SECRET_KEY with HKDF and distinct labels, so neither can stand
in for the other or for the chat-link signature. Rotating SECRET_KEY makes stored tenant
keys unreadable: those conversations then fail closed (no TMS call) until restarted.
"""

import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr

DERIVED_KEY_BYTES = 32  # AES-256
NONCE_BYTES = 12  # GCM's standard nonce size; random per seal
_SEAL_LABEL = b"rescueflow/eval-tenant-key/seal/v1"
_FINGERPRINT_LABEL = b"rescueflow/eval-tenant-key/fingerprint/v1"


class UnreadableTenantKeyError(Exception):
    """Sealed with another SECRET_KEY, or tampered with. Says nothing about the bytes."""


def _derive(secret_key: SecretStr, label: bytes) -> bytes:
    hkdf = HKDF(algorithm=hashes.SHA256(), length=DERIVED_KEY_BYTES, salt=None, info=label)
    return hkdf.derive(secret_key.get_secret_value().encode())


class TenantKeyCipher:
    def __init__(self, secret_key: SecretStr) -> None:
        self._aead = AESGCM(_derive(secret_key, _SEAL_LABEL))
        self._fingerprint_key = _derive(secret_key, _FINGERPRINT_LABEL)

    def __repr__(self) -> str:
        return "TenantKeyCipher(<secret>)"

    def seal(self, api_key: SecretStr) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, api_key.get_secret_value().encode(), _SEAL_LABEL)

    def open(self, sealed: bytes) -> SecretStr:
        nonce, ciphertext = sealed[:NONCE_BYTES], sealed[NONCE_BYTES:]
        try:
            return SecretStr(self._aead.decrypt(nonce, ciphertext, _SEAL_LABEL).decode())
        except (InvalidTag, ValueError, UnicodeDecodeError) as error:
            raise UnreadableTenantKeyError("the stored tenant key cannot be opened") from error

    def fingerprint(self, api_key: SecretStr) -> str:
        message = api_key.get_secret_value().encode()
        return hmac.new(self._fingerprint_key, message, hashlib.sha256).hexdigest()
