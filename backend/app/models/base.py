"""Declarative base, constraint naming and shared column helpers."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import DateTime, Enum, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeEngine

# Deterministic constraint names: Alembic can only drop/alter a constraint it
# can name, and tests assert on these names to prove the right rule fired.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Leaves room to add enum values later without widening the column.
ENUM_COLUMN_LENGTH = 32

# PostgreSQL INTEGER is 32-bit signed; larger values fail inside the driver.
POSTGRES_INT_MAX = 2**31 - 1

# A hex HMAC-SHA256 digest (app.security.pii.hash_phone). Enforced in Pydantic
# and in the database, so a raw phone number can never land in these columns.
PHONE_HASH_LENGTH = 64
PHONE_HASH_PATTERN = "^[0-9a-f]{64}$"


def phone_hash_check(column: str) -> str:
    """SQL for a CHECK constraint that only admits a hex HMAC digest."""
    return f"{column} ~ '{PHONE_HASH_PATTERN}'"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Every datetime column is timezone-aware (timestamptz). Naive times are how
    # UTC/IST mix-ups book re-attempts on the wrong day.
    type_annotation_map: ClassVar[dict[type, TypeEngine[Any]]] = {datetime: DateTime(timezone=True)}


def str_enum(enum_class: type[StrEnum], name: str) -> Enum:
    """VARCHAR column + CHECK constraint holding the enum's *values*."""
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=ENUM_COLUMN_LENGTH,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


# Mixin columns would otherwise land mid-table; keep id first, timestamps last.
_FIRST_COLUMN = -100
_LAST_COLUMNS = 100


class UuidPrimaryKeyMixin:
    # Random ids: safe to show in URLs and logs, and reveal nothing about volume.
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
        sort_order=_FIRST_COLUMN,
    )


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), sort_order=_LAST_COLUMNS
    )


class TimestampsMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), sort_order=_LAST_COLUMNS + 1
    )
