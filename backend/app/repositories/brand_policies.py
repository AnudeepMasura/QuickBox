"""Data access for brand policies (Phase 20)."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BrandPolicyRecord, NdrCase
from app.workflows.brand_policy import DEFAULT_BRAND_POLICY, BrandPolicy


@dataclass(frozen=True)
class BrandPolicyEntry:
    brand: str
    policy: BrandPolicy
    configured: bool  # False: the default, nothing stored yet
    updated_at: datetime | None


class BrandPolicyRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def policy_for(self, brand: str) -> BrandPolicy:
        record = await self._session.scalar(
            select(BrandPolicyRecord).where(BrandPolicyRecord.brand == brand)
        )
        return DEFAULT_BRAND_POLICY if record is None else _policy(record)

    async def knows(self, brand: str) -> bool:
        """A brand the feed sent a case for, or one with a stored policy: exact name."""
        has_case = select(NdrCase.id).where(NdrCase.brand == brand).exists()
        has_policy = select(BrandPolicyRecord.id).where(BrandPolicyRecord.brand == brand).exists()
        return bool(await self._session.scalar(select(has_case | has_policy)))

    async def save(
        self, brand: str, policy: BrandPolicy, *, author_id: uuid.UUID | None
    ) -> BrandPolicyEntry:
        values = {
            "tone": policy.tone,
            # Sorted: the same policy is always stored the same way.
            "allowed_actions": sorted(action.value for action in policy.allowed_actions),
            "languages": sorted(language.value for language in policy.languages),
            "hand_off_after_unclear": policy.hand_off_after_unclear,
            "updated_by": author_id,
        }
        statement = (
            insert(BrandPolicyRecord)
            .values(brand=brand, **values)
            # The column's onupdate never runs for ON CONFLICT DO UPDATE: set it here.
            .on_conflict_do_update(
                index_elements=[BrandPolicyRecord.brand],
                set_=values | {"updated_at": func.now()},
            )
            .returning(BrandPolicyRecord)
        )
        record = (await self._session.scalars(statement)).one()
        return BrandPolicyEntry(
            brand, _policy(record), configured=True, updated_at=record.updated_at
        )

    async def listing(self) -> list[BrandPolicyEntry]:
        """Every brand with a case or a policy, by name; the default where none is stored."""
        records = {
            record.brand: record
            for record in await self._session.scalars(select(BrandPolicyRecord))
        }
        with_cases = set(await self._session.scalars(select(NdrCase.brand).distinct()))
        return [
            BrandPolicyEntry(brand, _policy(record), configured=True, updated_at=record.updated_at)
            if (record := records.get(brand)) is not None
            else BrandPolicyEntry(brand, DEFAULT_BRAND_POLICY, configured=False, updated_at=None)
            for brand in sorted(with_cases | set(records))
        ]


def _policy(record: BrandPolicyRecord) -> BrandPolicy:
    return BrandPolicy.model_validate(
        {
            "tone": record.tone,
            "allowed_actions": record.allowed_actions,
            "languages": record.languages,
            "hand_off_after_unclear": record.hand_off_after_unclear,
        }
    )
