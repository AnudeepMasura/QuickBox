"""A case's timeline (Phase 17): what happened to the shipment, in order."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import CaseEventKind


class CaseEvent(Base):
    """One event. Immutable; written in the transaction of the change it records.

    `detail` holds closed values only (app/schemas/case_events.py): no personal data,
    so the retention job leaves the timeline alone.
    """

    __tablename__ = "case_events"
    __table_args__ = (
        # Serves "the timeline of a case, in order" (and the FK lookups).
        Index("ix_case_events_case_id_id", "case_id", "id"),
    )

    # Identity, not UUID: insertion order is the timeline order, even for events
    # written in the same transaction (same now()).
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_cases.id"))
    kind: Mapped[CaseEventKind] = mapped_column(str_enum(CaseEventKind, "kind"))
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # The desk user behind a desk action.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ops_users.id"))
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())
