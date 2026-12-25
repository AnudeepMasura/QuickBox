"""Repository behaviour against the real database."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message, NdrCase, TmsAction
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    Language,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.repositories.tms_actions import (
    DuplicateReattemptError,
    IdempotencyKeyReuseError,
    TmsActionRepository,
)
from tests.factories import make_new_case, make_ops_user, synthetic_phone_hash

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

REATTEMPT_PAYLOAD = {"date": "2026-12-24", "slot": "morning"}


async def _case(session: AsyncSession) -> NdrCase:
    case, _ = await CaseRepository(session).add_if_new(make_new_case())
    return case


# ---------- CaseRepository ----------


async def test_add_if_new_creates_a_pending_case(db_session: AsyncSession) -> None:
    new_case = make_new_case()

    case, created = await CaseRepository(db_session).add_if_new(new_case)

    assert created is True
    assert case.tms_ndr_id == new_case.tms_ndr_id
    assert case.status == CaseStatus.PENDING
    assert case.created_at is not None


async def test_add_if_new_keeps_one_case_per_ndr(db_session: AsyncSession) -> None:
    # Polling and the webhook can both deliver the same NDR: it must stay one case,
    # and the second delivery must not overwrite what we already stored.
    repo = CaseRepository(db_session)
    first, _ = await repo.add_if_new(make_new_case(brand="Original Brand"))

    again, created = await repo.add_if_new(
        make_new_case(tms_ndr_id=first.tms_ndr_id, brand="Changed Brand")
    )

    assert created is False
    assert again.id == first.id
    stored = await db_session.execute(
        select(func.count(), func.min(NdrCase.brand)).where(NdrCase.tms_ndr_id == first.tms_ndr_id)
    )
    assert stored.one() == (1, "Original Brand")


# ---------- SuppressionRepository ----------


async def test_suppression_add_is_idempotent(db_session: AsyncSession) -> None:
    repo = SuppressionRepository(db_session)
    phone_hash = synthetic_phone_hash(910_001)

    assert await repo.is_suppressed(phone_hash) is False
    assert await repo.add(phone_hash) is True
    assert await repo.add(phone_hash) is False
    assert await repo.is_suppressed(phone_hash) is True


async def test_suppression_records_the_case_that_triggered_it(db_session: AsyncSession) -> None:
    case = await _case(db_session)
    repo = SuppressionRepository(db_session)

    await repo.add(case.customer_phone_hash, source_case_id=case.id)

    assert await repo.is_suppressed(case.customer_phone_hash) is True


# ---------- TmsActionRepository ----------


async def test_create_pending_records_a_new_action(db_session: AsyncSession) -> None:
    case = await _case(db_session)

    action, created = await TmsActionRepository(db_session).create_pending(
        case_id=case.id,
        action_type=TmsActionType.REATTEMPT,
        idempotency_key="key-1",
        payload=REATTEMPT_PAYLOAD,
    )

    assert created is True
    assert action.status == TmsActionStatus.PENDING
    assert action.attempts == 0
    assert action.payload == REATTEMPT_PAYLOAD


async def test_create_pending_with_a_known_key_returns_the_existing_action(
    db_session: AsyncSession,
) -> None:
    # A retry after a crash re-derives the same key; it must not become a second write.
    case = await _case(db_session)
    repo = TmsActionRepository(db_session)
    request = {
        "case_id": case.id,
        "action_type": TmsActionType.REATTEMPT,
        "idempotency_key": "key-1",
        "payload": REATTEMPT_PAYLOAD,
    }
    first, _ = await repo.create_pending(**request)

    again, created = await repo.create_pending(**request)

    assert created is False
    assert again.id == first.id


async def test_reusing_a_key_for_a_different_request_is_an_error(
    db_session: AsyncSession,
) -> None:
    case = await _case(db_session)
    repo = TmsActionRepository(db_session)
    await repo.create_pending(
        case_id=case.id,
        action_type=TmsActionType.REATTEMPT,
        idempotency_key="key-1",
        payload=REATTEMPT_PAYLOAD,
    )

    with pytest.raises(IdempotencyKeyReuseError):
        await repo.create_pending(
            case_id=case.id,
            action_type=TmsActionType.REATTEMPT,
            idempotency_key="key-1",
            payload={"date": "2026-12-25", "slot": "evening"},
        )


async def test_second_live_reattempt_raises_and_leaves_the_session_usable(
    db_session: AsyncSession,
) -> None:
    case = await _case(db_session)
    repo = TmsActionRepository(db_session)
    await repo.create_pending(
        case_id=case.id,
        action_type=TmsActionType.REATTEMPT,
        idempotency_key="key-1",
        payload=REATTEMPT_PAYLOAD,
    )

    with pytest.raises(DuplicateReattemptError):
        await repo.create_pending(
            case_id=case.id,
            action_type=TmsActionType.REATTEMPT,
            idempotency_key="key-2",
            payload={"date": "2026-12-25", "slot": "evening"},
        )

    # The failed INSERT was confined to a SAVEPOINT, so the transaction still works.
    count = await db_session.scalar(
        select(func.count()).select_from(TmsAction).where(TmsAction.case_id == case.id)
    )
    assert count == 1


# ---------- TmsActionRepository: state transitions ----------


async def _pending_action(session: AsyncSession) -> TmsAction:
    case = await _case(session)
    action, _ = await TmsActionRepository(session).create_pending(
        case_id=case.id,
        action_type=TmsActionType.OPT_OUT,
        idempotency_key=f"key-{case.id}",
        payload={},
    )
    return action


async def _reload(session: AsyncSession, action: TmsAction) -> TmsAction:
    await session.refresh(action)
    return action


async def test_start_attempt_counts_each_send(db_session: AsyncSession) -> None:
    action = await _pending_action(db_session)
    repo = TmsActionRepository(db_session)

    assert await repo.start_attempt(action.id) == 1
    assert await repo.start_attempt(action.id) == 2


async def test_finish_records_the_outcome_once(db_session: AsyncSession) -> None:
    action = await _pending_action(db_session)
    repo = TmsActionRepository(db_session)

    finished = await repo.finish(
        action.id, status=TmsActionStatus.FAILED, http_status=422, error_code="NOT_SERVICEABLE"
    )

    action = await _reload(db_session, action)
    assert finished is True
    assert (action.status, action.last_http_status, action.last_error_code) == (
        TmsActionStatus.FAILED,
        422,
        "NOT_SERVICEABLE",
    )
    assert action.completed_at is not None


async def test_a_finished_action_never_changes_outcome(db_session: AsyncSession) -> None:
    # pending → succeeded|failed only: a late, conflicting result must not flip it.
    action = await _pending_action(db_session)
    repo = TmsActionRepository(db_session)
    await repo.finish(action.id, status=TmsActionStatus.SUCCEEDED, http_status=200, error_code=None)

    finished = await repo.finish(
        action.id, status=TmsActionStatus.FAILED, http_status=None, error_code="PROTOCOL_ERROR"
    )

    action = await _reload(db_session, action)
    assert finished is False
    assert (action.status, action.last_error_code) == (TmsActionStatus.SUCCEEDED, None)


async def test_a_transient_failure_keeps_the_action_pending(db_session: AsyncSession) -> None:
    action = await _pending_action(db_session)
    repo = TmsActionRepository(db_session)

    await repo.record_transient_failure(action.id, http_status=503, error_code="TRANSIENT")

    action = await _reload(db_session, action)
    assert (action.status, action.last_http_status, action.last_error_code) == (
        TmsActionStatus.PENDING,
        503,
        "TRANSIENT",
    )
    assert action.completed_at is None


async def test_finish_rejects_pending_as_an_outcome(db_session: AsyncSession) -> None:
    action = await _pending_action(db_session)

    with pytest.raises(ValueError, match="succeeded or failed"):
        await TmsActionRepository(db_session).finish(
            action.id, status=TmsActionStatus.PENDING, http_status=None, error_code=None
        )


# ---------- ConversationRepository ----------


async def test_conversations_for_an_awb_come_newest_first_with_their_case_status(
    db_session: AsyncSession,
) -> None:
    cases = CaseRepository(db_session)
    first, _ = await cases.add_if_new(make_new_case(awb="AWBREPO00000001"))
    second, _ = await cases.add_if_new(make_new_case(awb="AWBREPO00000001"))
    other, _ = await cases.add_if_new(make_new_case(awb="AWBREPO00000002"))
    conversations = ConversationRepository(db_session)
    older = await conversations.open(first.id, language=Language.EN)
    newer = await conversations.open(second.id, language=Language.EN)
    await conversations.open(other.id, language=Language.EN)
    await db_session.execute(
        update(Conversation)
        .where(Conversation.id == older.id)
        .values(created_at=func.now() - timedelta(hours=1))
    )
    await cases.close(second.id, CaseOutcome.SUPPRESSED)

    found = await conversations.for_awb("AWBREPO00000001")

    assert found == [(newer.id, CaseStatus.CLOSED), (older.id, CaseStatus.PENDING)]


async def test_an_awb_without_a_conversation_finds_nothing(db_session: AsyncSession) -> None:
    await CaseRepository(db_session).add_if_new(make_new_case(awb="AWBREPO00000003"))

    assert await ConversationRepository(db_session).for_awb("AWBREPO00000003") == []


async def test_a_new_message_moves_its_conversation_to_the_top(db_session: AsyncSession) -> None:
    # The desk list sorts on last_message_at; whoever stores a message keeps it current.
    case = await _case(db_session)
    repository = ConversationRepository(db_session)
    conversation = await repository.open(case.id, language=Language.EN)
    await db_session.execute(
        update(Conversation)
        .where(Conversation.id == conversation.id)
        .values(last_message_at=func.now() - timedelta(days=1))
    )

    message = await repository.add_message(
        conversation.id, sender=MessageSender.CUSTOMER, body="hello"
    )

    row = (
        await db_session.execute(
            select(Conversation.last_message_at, Message.created_at)
            .join(Message, Message.conversation_id == Conversation.id)
            .where(Message.id == message.id)
        )
    ).one()
    assert row.last_message_at == row.created_at


async def test_a_desk_message_records_its_author(db_session: AsyncSession) -> None:
    case = await _case(db_session)
    user = make_ops_user()
    db_session.add(user)
    repository = ConversationRepository(db_session)
    conversation = await repository.open(case.id, language=Language.EN)

    message = await repository.add_message(
        conversation.id, sender=MessageSender.DESK, body="Hello from the desk", author_id=user.id
    )

    assert message.author_id == user.id
