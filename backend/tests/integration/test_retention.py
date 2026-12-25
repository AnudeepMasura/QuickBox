"""Retention: personal data leaves a case some time after it closed (docs/05, docs/08).

What goes: the customer's name, the courier's remark, the text of every customer,
bot and desk message, the draft, and the body of finished writes (an address
write holds the address). What stays: the phone hash (the opt-out list must keep
working), outcomes, timestamps and counters (the ops head's numbers), system
notes (the desk's audit trail). A write left pending (stuck or abandoned, handed
to a person) loses its body too and is marked failed; a case whose write may still
be sent (conversation at `submitting`) waits until it settles.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase, TmsAction
from app.models.enums import (
    CaseOutcome,
    ConversationStage,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from app.models.ops_user import OpsSession
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.outreach import OutreachService
from app.services.retention import (
    NOT_SENT_BEFORE_REMOVAL,
    PERSONAL_DATA_REMOVED,
    RetentionResult,
    RetentionService,
)
from tests.factories import make_new_case, make_ops_user, synthetic_phone_hash

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

NOW = datetime(2027, 4, 1, 6, 30, tzinfo=UTC)
RETAIN_FOR = timedelta(days=90)
ADDRESS_TEXT = "Flat 9, Rose Villa, Kadamba Road, near City Mall, 799034"
NOTE = "Took over the conversation."


def service(sessions: Sessions) -> RetentionService:
    return RetentionService(sessions, retain_for=RETAIN_FOR, clock=lambda: NOW)


async def make_closed_case(
    sessions: Sessions, *, closed_ago: timedelta | None, n: int = 1
) -> uuid.UUID:
    """A case with a conversation, messages of every sender, a draft and two writes:
    one done, one address write that never finished (stuck, handed to a person).

    `closed_ago` None leaves the case open.
    """
    new_case = make_new_case(
        awb=f"AWBRET{n:04d}",
        tms_ndr_id=f"NDRRET{n:04d}",
        customer_phone_hash=synthetic_phone_hash(n),
    )
    async with sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(new_case)
        case_id = case.id
    await OutreachService(sessions).open_conversations()
    async with sessions.begin() as session:
        conversation_id = (
            await session.scalars(select(Conversation.id).where(Conversation.case_id == case_id))
        ).one()
        desk_user = make_ops_user()
        session.add(desk_user)
        await session.flush()
        conversations = ConversationRepository(session)
        await conversations.add_message(
            conversation_id, sender=MessageSender.CUSTOMER, body=ADDRESS_TEXT
        )
        await conversations.add_message(conversation_id, sender=MessageSender.SYSTEM, body=NOTE)
        await conversations.add_message(
            conversation_id,
            sender=MessageSender.DESK,
            body="Thanks, we have your address.",
            author_id=desk_user.id,
        )
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(draft={"action": "address_update", "line1": "Flat 9, Rose Villa"})
        )
        session.add_all(
            [
                TmsAction(
                    case_id=case_id,
                    action_type=TmsActionType.ADDRESS_UPDATE,
                    idempotency_key=f"key-done-{n}",
                    payload={"line1": "Flat 9, Rose Villa", "pincode": "799034"},
                    status=TmsActionStatus.SUCCEEDED,
                ),
                TmsAction(
                    case_id=case_id,
                    action_type=TmsActionType.ADDRESS_UPDATE,
                    idempotency_key=f"key-pending-{n}",
                    payload={"line1": "Flat 9, Rose Villa", "pincode": "799034"},
                    status=TmsActionStatus.PENDING,
                ),
            ]
        )
        if closed_ago is not None:
            await CaseRepository(session).close(case_id, CaseOutcome.ADDRESS_UPDATED)
            await session.execute(
                update(NdrCase).where(NdrCase.id == case_id).values(closed_at=NOW - closed_ago)
            )
    return case_id


async def bodies(sessions: Sessions, case_id: uuid.UUID) -> dict[MessageSender, list[str]]:
    async with sessions() as session:
        rows = (
            await session.execute(
                select(Message.sender, Message.body)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(Conversation.case_id == case_id)
                .order_by(Message.id)
            )
        ).all()
    found: dict[MessageSender, list[str]] = {}
    for sender, body in rows:
        found.setdefault(sender, []).append(body)
    return found


async def load_case(sessions: Sessions, case_id: uuid.UUID) -> NdrCase:
    async with sessions() as session:
        case = await session.get(NdrCase, case_id, populate_existing=True)
        assert case is not None
        return case


async def writes(
    sessions: Sessions, case_id: uuid.UUID
) -> dict[str, tuple[TmsActionStatus, dict[str, str], str | None]]:
    """Each write of the case by key: (status, payload, last error code)."""
    async with sessions() as session:
        rows = (
            await session.execute(
                select(
                    TmsAction.idempotency_key,
                    TmsAction.status,
                    TmsAction.payload,
                    TmsAction.last_error_code,
                ).where(TmsAction.case_id == case_id)
            )
        ).all()
    return {key: (status, payload, code) for key, status, payload, code in rows}


async def stored_draft(sessions: Sessions, case_id: uuid.UUID) -> dict[str, str]:
    async with sessions() as session:
        draft = await session.scalar(
            select(Conversation.draft).where(Conversation.case_id == case_id)
        )
    assert draft is not None
    return draft


async def test_a_case_closed_longer_than_the_retention_period_loses_its_personal_data(
    db_sessions: Sessions,
) -> None:
    case_id = await make_closed_case(db_sessions, closed_ago=RETAIN_FOR + timedelta(days=1))
    before = await load_case(db_sessions, case_id)

    result = await service(db_sessions).purge()

    assert result.cases == 1
    case = await load_case(db_sessions, case_id)
    assert case.customer_name == PERSONAL_DATA_REMOVED
    assert case.courier_remark == PERSONAL_DATA_REMOVED
    assert case.personal_data_removed_at == NOW
    # What the opt-out list and the ops head's numbers need stays.
    assert case.customer_phone_hash == before.customer_phone_hash
    assert (case.outcome, case.closed_at) == (before.outcome, before.closed_at)
    texts = await bodies(db_sessions, case_id)
    for sender in (MessageSender.CUSTOMER, MessageSender.BOT, MessageSender.DESK):
        assert set(texts[sender]) == {PERSONAL_DATA_REMOVED}
    assert texts[MessageSender.SYSTEM] == [NOTE]
    assert await stored_draft(db_sessions, case_id) == {}
    # Nothing sends a write of a long-closed case again: every body goes, and the
    # one left pending says it was never finished.
    assert await writes(db_sessions, case_id) == {
        "key-done-1": (TmsActionStatus.SUCCEEDED, {}, None),
        "key-pending-1": (TmsActionStatus.FAILED, {}, NOT_SENT_BEFORE_REMOVAL),
    }


async def test_a_case_whose_write_may_still_be_sent_waits_until_it_settles(
    db_sessions: Sessions,
) -> None:
    # STOP closes the case at once while its TMS write may still be retried.
    case_id = await make_closed_case(db_sessions, closed_ago=RETAIN_FOR + timedelta(days=1))
    async with db_sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.case_id == case_id)
            .values(stage=ConversationStage.SUBMITTING)
        )

    result = await service(db_sessions).purge()

    assert result.cases == 0
    case = await load_case(db_sessions, case_id)
    assert case.personal_data_removed_at is None
    assert await stored_draft(db_sessions, case_id) != {}
    pending = (await writes(db_sessions, case_id))["key-pending-1"]
    assert pending == (
        TmsActionStatus.PENDING,
        {"line1": "Flat 9, Rose Villa", "pincode": "799034"},
        None,
    )


async def test_the_opt_out_list_still_knows_the_customer_afterwards(db_sessions: Sessions) -> None:
    case_id = await make_closed_case(db_sessions, closed_ago=RETAIN_FOR + timedelta(days=1))
    phone_hash = (await load_case(db_sessions, case_id)).customer_phone_hash
    async with db_sessions.begin() as session:
        await SuppressionRepository(session).add(phone_hash)

    await service(db_sessions).purge()

    async with db_sessions() as session:
        assert await SuppressionRepository(session).is_suppressed(phone_hash)


async def test_open_and_recently_closed_cases_are_kept(db_sessions: Sessions) -> None:
    recent = await make_closed_case(db_sessions, closed_ago=RETAIN_FOR - timedelta(days=1), n=1)
    still_open = await make_closed_case(db_sessions, closed_ago=None, n=2)

    result = await service(db_sessions).purge()

    assert result.cases == 0
    for case_id in (recent, still_open):
        case = await load_case(db_sessions, case_id)
        assert case.customer_name != PERSONAL_DATA_REMOVED
        assert case.personal_data_removed_at is None
        assert ADDRESS_TEXT in (await bodies(db_sessions, case_id))[MessageSender.CUSTOMER]


async def test_a_second_run_finds_nothing_more_to_remove(db_sessions: Sessions) -> None:
    await make_closed_case(db_sessions, closed_ago=RETAIN_FOR + timedelta(days=1))
    await service(db_sessions).purge()

    assert await service(db_sessions).purge() == RetentionResult(cases=0, sessions=0)


async def test_expired_ops_sessions_go_and_live_ones_stay(db_sessions: Sessions) -> None:
    async with db_sessions.begin() as session:
        user = make_ops_user()
        session.add(user)
        await session.flush()
        session.add_all(
            [
                OpsSession(user_id=user.id, token_hash="a" * 64, expires_at=NOW - timedelta(1)),
                OpsSession(user_id=user.id, token_hash="b" * 64, expires_at=NOW + timedelta(1)),
            ]
        )

    result = await service(db_sessions).purge()

    assert result.sessions == 1
    async with db_sessions() as session:
        left = (await session.scalars(select(OpsSession.token_hash))).all()
    assert left == ["b" * 64]
