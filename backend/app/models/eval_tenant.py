"""An evaluator's TMS sandbox tenant (Phase 15, docs/13-evaluator-api.md)."""

from sqlalchemy import LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampsMixin, UuidPrimaryKeyMixin

KEY_FINGERPRINT_LENGTH = 64  # hex HMAC-SHA256


class EvalTenant(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    """The key an evaluator gave us, kept for the rest of their conversations.

    Their later messages carry no key, yet each one may need a TMS read or write with it.
    Stored sealed (AES-256-GCM, app/security/tenant_keys.py) and found by a keyed
    fingerprint, never the key itself: a database dump alone reveals no key.
    """

    __tablename__ = "eval_tenants"

    key_fingerprint: Mapped[str] = mapped_column(String(KEY_FINGERPRINT_LENGTH), unique=True)
    key_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
