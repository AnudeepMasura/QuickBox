"""Ops staff who sign in to the dashboard, and their sessions (Phase 7).

No customer data here. Passwords are stored only as argon2id hashes
(app/security/passwords.py) and session tokens only as their SHA-256, so a
leaked table lets nobody sign in.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampsMixin, UuidPrimaryKeyMixin, str_enum
from app.models.enums import OpsRole

USERNAME_MAX_LENGTH = 64
# Lower case only: "Asha" and "asha" must not become two accounts.
USERNAME_PATTERN = "^[a-z0-9._-]{3,64}$"
# An encoded argon2id hash is about 100 characters; room for stronger parameters.
PASSWORD_HASH_MAX_LENGTH = 255
# Session tokens are stored as a hex SHA-256 digest.
SHA256_HEX_LENGTH = 64
SHA256_HEX_PATTERN = "^[0-9a-f]{64}$"


class OpsUser(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    __tablename__ = "ops_users"
    __table_args__ = (CheckConstraint(f"username ~ '{USERNAME_PATTERN}'", name="username_format"),)

    username: Mapped[str] = mapped_column(String(USERNAME_MAX_LENGTH), unique=True)
    password_hash: Mapped[str] = mapped_column(String(PASSWORD_HASH_MAX_LENGTH))
    role: Mapped[OpsRole] = mapped_column(str_enum(OpsRole, "ops_role"))
    # Off: every session stops working at once (checked on each request).
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())


class OpsAdminBootstrap(CreatedAtMixin, Base):
    """Permanent singleton recording that initial admin setup has completed."""

    __tablename__ = "ops_admin_bootstrap"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class OpsSession(UuidPrimaryKeyMixin, CreatedAtMixin, Base):
    """One signed-in browser. Sign-out deletes the row."""

    __tablename__ = "ops_sessions"
    __table_args__ = (
        CheckConstraint(f"token_hash ~ '{SHA256_HEX_PATTERN}'", name="token_hash_is_sha256"),
    )

    token_hash: Mapped[str] = mapped_column(String(SHA256_HEX_LENGTH), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ops_users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime]
