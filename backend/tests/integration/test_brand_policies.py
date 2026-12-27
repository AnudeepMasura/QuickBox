"""Brand policies in the database (Phase 20): stored per brand, the default otherwise.

The value lists are business invariants, so the database refuses what the model would:
an unknown action (the opt-out included), no language, a hand-off later than global.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import column, func, insert, select, table, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.brand_policy import BrandPolicyRecord
from app.models.enums import Language
from app.repositories.brand_policies import BrandPolicyRepository
from app.workflows.brand_policy import DEFAULT_BRAND_POLICY, BrandAction, BrandPolicy, Tone
from tests.factories import make_case, make_ops_user

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

# No column types: every value reaches Postgres as sent, so its own CHECKs answer
# (the model's Enum type would refuse a bad tone in Python first).
UNTYPED = table(
    "brand_policies",
    *(
        column(name)
        for name in ("brand", "tone", "allowed_actions", "languages", "hand_off_after_unclear")
    ),
)

STRICT = BrandPolicy(
    tone=Tone.FORMAL,
    allowed_actions=frozenset({BrandAction.REATTEMPT}),
    languages=frozenset({Language.EN, Language.HI}),
    hand_off_after_unclear=1,
)


async def test_a_brand_with_no_policy_gets_the_default(db_session: AsyncSession) -> None:
    assert await BrandPolicyRepository(db_session).policy_for("Never Configured") == (
        DEFAULT_BRAND_POLICY
    )


async def test_a_saved_policy_is_read_back(db_session: AsyncSession) -> None:
    author = make_ops_user()
    db_session.add(author)
    await db_session.flush()
    repository = BrandPolicyRepository(db_session)

    await repository.save("Strict Brand", STRICT, author_id=author.id)

    assert await repository.policy_for("Strict Brand") == STRICT
    record = await db_session.scalar(
        select(BrandPolicyRecord).where(BrandPolicyRecord.brand == "Strict Brand")
    )
    assert record is not None and record.updated_by == author.id  # who changed it


async def test_saving_again_replaces_the_policy(db_session: AsyncSession) -> None:
    repository = BrandPolicyRepository(db_session)
    await repository.save("Strict Brand", STRICT, author_id=None)

    saved = await repository.save("Strict Brand", DEFAULT_BRAND_POLICY, author_id=None)

    assert saved.policy == DEFAULT_BRAND_POLICY  # not the first save's row, still in the session
    assert await repository.policy_for("Strict Brand") == DEFAULT_BRAND_POLICY
    count = await db_session.scalar(
        select(func.count())
        .select_from(BrandPolicyRecord)
        .where(BrandPolicyRecord.brand == "Strict Brand")
    )
    assert count == 1


async def test_saving_again_moves_the_change_time(db_session: AsyncSession) -> None:
    # ON CONFLICT DO UPDATE skips a column's onupdate: the save must set it itself.
    # Backdated, because every test transaction here shares one now().
    repository = BrandPolicyRepository(db_session)
    await repository.save("Timed Brand", STRICT, author_id=None)
    earlier = datetime(2026, 1, 1, tzinfo=UTC)
    await db_session.execute(
        update(BrandPolicyRecord)
        .where(BrandPolicyRecord.brand == "Timed Brand")
        .values(updated_at=earlier)
    )

    saved = await repository.save("Timed Brand", DEFAULT_BRAND_POLICY, author_id=None)

    assert saved.configured
    assert saved.updated_at is not None and saved.updated_at > earlier


async def test_a_brand_is_known_by_a_case_or_a_stored_policy(db_session: AsyncSession) -> None:
    db_session.add(make_case(brand="Cased Test Brand"))
    await db_session.flush()
    repository = BrandPolicyRepository(db_session)
    await repository.save("Stored Test Brand", STRICT, author_id=None)

    assert await repository.knows("Cased Test Brand")
    assert await repository.knows("Stored Test Brand")
    assert not await repository.knows("cased test brand")  # the feed's exact name
    assert not await repository.knows("Typo Test Brand")


async def test_the_list_shows_brands_with_cases_and_configured_brands(
    db_session: AsyncSession,
) -> None:
    db_session.add_all([make_case(brand="Alpha Test Brand"), make_case(brand="Beta Test Brand")])
    await db_session.flush()
    repository = BrandPolicyRepository(db_session)
    await repository.save("Beta Test Brand", STRICT, author_id=None)
    await repository.save("Gamma Test Brand", STRICT, author_id=None)

    listing = {
        entry.brand: entry
        for entry in await repository.listing()
        if entry.brand.endswith("Test Brand")
    }

    assert sorted(listing) == ["Alpha Test Brand", "Beta Test Brand", "Gamma Test Brand"]
    assert (listing["Alpha Test Brand"].policy, listing["Alpha Test Brand"].configured) == (
        DEFAULT_BRAND_POLICY,
        False,
    )
    assert (listing["Beta Test Brand"].policy, listing["Beta Test Brand"].configured) == (
        STRICT,
        True,
    )


@pytest.mark.parametrize(
    ("bad", "constraint"),
    [
        # STOP is no brand setting.
        ({"allowed_actions": ["opt_out"]}, "ck_brand_policies_allowed_actions_known"),
        ({"allowed_actions": ["refund"]}, "ck_brand_policies_allowed_actions_known"),
        ({"languages": []}, "ck_brand_policies_speaks_a_language"),
        ({"languages": ["fr"]}, "ck_brand_policies_languages_known"),
        ({"hand_off_after_unclear": 0}, "ck_brand_policies_hand_off_within_global_limit"),
        ({"hand_off_after_unclear": 3}, "ck_brand_policies_hand_off_within_global_limit"),
        ({"tone": "sarcastic"}, "ck_brand_policies_tone"),
    ],
)
async def test_the_database_refuses_a_policy_outside_the_limits(
    db_session: AsyncSession, bad: dict[str, Any], constraint: str
) -> None:
    row = {
        "brand": "Bad Brand",
        "tone": "friendly",
        "allowed_actions": ["reattempt"],
        "languages": ["en"],
        "hand_off_after_unclear": 2,
    } | bad

    with pytest.raises(IntegrityError, match=constraint):
        async with db_session.begin_nested():
            await db_session.execute(insert(UNTYPED).values(**row))
