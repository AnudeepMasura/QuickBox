"""Brand policies (Phase 20): the ops head reads and sets what the bot may do per brand.

The policy is read again for every customer message (ConversationService), every
opener and every reminder, so a change applies from the next message on.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.brand_policies import BrandPolicyEntry, BrandPolicyRepository
from app.schemas.brand_policies import BrandPolicyIn, BrandPolicyOut


class UnknownBrandError(LookupError):
    """No case and no stored policy has this brand: most likely a typo."""


class BrandPolicyService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def listing(self) -> list[BrandPolicyOut]:
        async with self._sessions() as session:
            return [_out(entry) for entry in await BrandPolicyRepository(session).listing()]

    async def save(self, change: BrandPolicyIn, *, author_id: uuid.UUID) -> BrandPolicyOut:
        async with self._sessions.begin() as session:
            repository = BrandPolicyRepository(session)
            # The feed's exact name: a policy saved under a typo would apply to nobody.
            if not await repository.knows(change.brand):
                raise UnknownBrandError
            entry = await repository.save(change.brand, change.policy(), author_id=author_id)
            return _out(entry)


def _out(entry: BrandPolicyEntry) -> BrandPolicyOut:
    policy = entry.policy
    return BrandPolicyOut(
        brand=entry.brand,
        tone=policy.tone,
        allowed_actions=sorted(policy.allowed_actions),
        languages=sorted(policy.languages),
        hand_off_after_unclear=policy.hand_off_after_unclear,
        configured=entry.configured,
        updated_at=entry.updated_at,
    )
