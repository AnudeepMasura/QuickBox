"""Rules the database itself enforces.

These hold for every code path (worker, API, desk tool, a manual SQL fix), not
just for code that remembers to check. Each test names the exact constraint it
expects, so it cannot pass on an unrelated error.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CaseEvent,
    Conversation,
    EvalTenant,
    Message,
    NdrCase,
    Suppression,
    TmsAction,
)
from app.models.enums import (
    CaseEventKind,
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from tests.factories import make_case, make_ops_user, synthetic_phone_hash

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

CLOSED_AT = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
RAW_PHONE = "9876543210"
REATTEMPT_PAYLOAD = {"date": "2026-12-24", "slot": "morning"}


async def _add(session: AsyncSession, *rows: Any) -> None:
    session.add_all(rows)
    await session.flush()


async def _expect_violation(session: AsyncSession, constraint: str, *rows: Any) -> None:
    session.add_all(rows)
    with pytest.raises(IntegrityError, match=constraint):
        await session.flush()


async def _saved_case(session: AsyncSession) -> NdrCase:
    case = make_case()
    await _add(session, case)
    return case


def _action(
    case_id: Any,
    key: str,
    *,
    action_type: TmsActionType = TmsActionType.REATTEMPT,
    status: TmsActionStatus = TmsActionStatus.PENDING,
) -> TmsAction:
    return TmsAction(
        case_id=case_id,
        action_type=action_type,
        idempotency_key=key,
        payload=REATTEMPT_PAYLOAD,
        status=status,
    )


def _tenant(n: int = 1) -> EvalTenant:
    return EvalTenant(key_fingerprint=f"{n:064x}", key_ciphertext=b"sealed")


# ---------- ndr_cases ----------


async def test_tms_ndr_id_is_unique(db_session: AsyncSession) -> None:
    first = await _saved_case(db_session)

    await _expect_violation(
        db_session, "uq_ndr_cases_tms_ndr_id", make_case(tms_ndr_id=first.tms_ndr_id)
    )


async def test_closed_case_must_have_an_outcome(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session,
        "ck_ndr_cases_outcome_iff_closed",
        make_case(status=CaseStatus.CLOSED, closed_at=CLOSED_AT),
    )


async def test_open_case_cannot_have_an_outcome(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session,
        "ck_ndr_cases_outcome_iff_closed",
        make_case(status=CaseStatus.IN_PROGRESS, outcome=CaseOutcome.REATTEMPT_BOOKED),
    )


async def test_closed_case_must_record_when_it_closed(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session,
        "ck_ndr_cases_closed_at_iff_closed",
        make_case(status=CaseStatus.CLOSED, outcome=CaseOutcome.RTO_REQUESTED),
    )


async def test_closed_case_with_outcome_and_time_is_accepted(db_session: AsyncSession) -> None:
    case = make_case(
        status=CaseStatus.CLOSED, outcome=CaseOutcome.REATTEMPT_BOOKED, closed_at=CLOSED_AT
    )

    await _add(db_session, case)

    assert case.created_at is not None


async def test_new_case_defaults_to_pending(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    assert case.status == CaseStatus.PENDING
    assert case.outcome is None


async def test_raw_phone_number_cannot_be_stored_as_hash(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session,
        "ck_ndr_cases_customer_phone_hash_is_hmac",
        make_case(customer_phone_hash=RAW_PHONE),
    )


async def test_database_rejects_unknown_reason_code(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    # Raw SQL on purpose: bypasses the ORM's own enum check, so this proves the
    # database is a real last line of defence.
    with pytest.raises(IntegrityError, match="ck_ndr_cases_reason_code"):
        await db_session.execute(
            text("UPDATE ndr_cases SET reason_code = 'MADE_UP' WHERE id = :id"), {"id": case.id}
        )


async def test_attempt_number_must_be_positive(db_session: AsyncSession) -> None:
    await _expect_violation(db_session, "ck_ndr_cases_attempt_no_positive", make_case(attempt_no=0))


async def test_cod_amount_cannot_be_negative(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session, "ck_ndr_cases_cod_amount_not_negative", make_case(cod_amount_inr=-1)
    )


# ---------- conversations / messages ----------


async def test_a_case_of_an_evaluator_tenant_is_an_evaluation_case(
    db_session: AsyncSession,
) -> None:
    # Phase 15: the tenant decides which TMS key the case uses; a feed case has none.
    tenant = _tenant()
    await _add(db_session, tenant)

    await _expect_violation(
        db_session,
        "ck_ndr_cases_tenant_case_is_evaluation",
        make_case(eval_tenant_id=tenant.id, is_evaluation=False),
    )


async def test_an_evaluator_tenant_has_one_open_case_per_shipment(
    db_session: AsyncSession,
) -> None:
    # Two live conversations on one shipment could each confirm a re-attempt.
    tenant = _tenant()
    await _add(db_session, tenant)
    first = make_case(eval_tenant_id=tenant.id, is_evaluation=True)
    await _add(db_session, first)

    await _expect_violation(
        db_session,
        "uq_ndr_cases_open_evaluation_shipment",
        make_case(awb=first.awb, eval_tenant_id=tenant.id, is_evaluation=True),
    )


async def test_a_closed_evaluation_case_leaves_room_for_a_new_one(
    db_session: AsyncSession,
) -> None:
    tenant, other_tenant = _tenant(1), _tenant(2)
    await _add(db_session, tenant, other_tenant)
    closed = make_case(
        eval_tenant_id=tenant.id,
        is_evaluation=True,
        status=CaseStatus.CLOSED,
        outcome=CaseOutcome.RTO_REQUESTED,
        closed_at=CLOSED_AT,
    )
    await _add(db_session, closed)

    await _add(
        db_session,
        make_case(awb=closed.awb, eval_tenant_id=tenant.id, is_evaluation=True),
        # Another tenant's shipment of the same AWB, and a feed case of it: their own.
        make_case(awb=closed.awb, eval_tenant_id=other_tenant.id, is_evaluation=True),
        make_case(awb=closed.awb),
    )


async def test_an_evaluator_key_is_stored_once(db_session: AsyncSession) -> None:
    await _add(db_session, _tenant(1))

    await _expect_violation(db_session, "uq_eval_tenants_key_fingerprint", _tenant(1))


async def test_a_timeline_event_belongs_to_a_real_case(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session,
        "fk_case_events_case_id_ndr_cases",
        CaseEvent(case_id=uuid.uuid4(), kind=CaseEventKind.CONTACTED),
    )


async def test_a_timeline_event_names_a_real_desk_user(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    await _expect_violation(
        db_session,
        "fk_case_events_actor_id_ops_users",
        CaseEvent(case_id=case.id, kind=CaseEventKind.TAKEN_OVER, actor_id=uuid.uuid4()),
    )


async def test_database_rejects_an_unknown_timeline_event(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    # Raw SQL on purpose: bypasses the ORM's own enum check.
    with pytest.raises(IntegrityError, match="ck_case_events_kind"):
        await db_session.execute(
            text("INSERT INTO case_events (case_id, kind) VALUES (:id, 'teleported')"),
            {"id": case.id},
        )


async def test_case_has_at_most_one_conversation(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    await _add(db_session, Conversation(case_id=case.id))

    await _expect_violation(db_session, "uq_conversations_case_id", Conversation(case_id=case.id))


async def test_database_rejects_an_unknown_conversation_stage(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    conversation = Conversation(case_id=case.id)
    await _add(db_session, conversation)

    with pytest.raises(IntegrityError, match="ck_conversations_stage"):
        await db_session.execute(
            text("UPDATE conversations SET stage = 'made_up' WHERE id = :id"),
            {"id": conversation.id},
        )


@pytest.mark.parametrize(
    "column",
    [
        "unclear_count",
        "llm_calls",
        "llm_prompt_tokens",
        "llm_output_tokens",
        "llm_thinking_tokens",
        "pincode_checks",
    ],
)
async def test_conversation_counters_cannot_be_negative(
    db_session: AsyncSession, column: str
) -> None:
    case = await _saved_case(db_session)
    conversation = Conversation(case_id=case.id)
    await _add(db_session, conversation)

    # A Core UPDATE: no ORM check in between, the database must refuse it itself.
    with pytest.raises(IntegrityError, match=f"ck_conversations_{column}_not_negative"):
        await db_session.execute(
            update(Conversation).where(Conversation.id == conversation.id).values({column: -1})
        )


async def test_a_new_conversation_starts_open_with_an_empty_draft(
    db_session: AsyncSession,
) -> None:
    case = await _saved_case(db_session)
    # Raw SQL: the server defaults, not the ORM's, must give a valid state.
    row = (
        await db_session.execute(
            text(
                "INSERT INTO conversations (case_id) VALUES (:case_id) "
                "RETURNING stage, draft, unclear_count, llm_calls"
            ),
            {"case_id": case.id},
        )
    ).one()

    assert tuple(row) == ("open", {}, 0, 0)


async def test_message_body_cannot_be_empty(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    conversation = Conversation(case_id=case.id)
    await _add(db_session, conversation)

    await _expect_violation(
        db_session,
        "ck_messages_body_not_empty",
        Message(conversation_id=conversation.id, sender=MessageSender.BOT, body=""),
    )


async def test_the_database_accepts_a_case_closed_by_the_desk(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    await db_session.execute(
        update(NdrCase)
        .where(NdrCase.id == case.id)
        .values(status=CaseStatus.CLOSED, outcome=CaseOutcome.CLOSED_BY_DESK, closed_at=CLOSED_AT)
    )
    await db_session.refresh(case)

    assert case.outcome is CaseOutcome.CLOSED_BY_DESK


async def test_only_a_desk_conversation_has_a_desk_user(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    user = make_ops_user()
    await _add(db_session, user)

    await _expect_violation(
        db_session,
        "ck_conversations_desk_user_only_for_desk",
        Conversation(case_id=case.id, handler=ConversationHandler.BOT, desk_user_id=user.id),
    )


async def test_a_desk_message_names_its_author(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    conversation = Conversation(case_id=case.id)
    await _add(db_session, conversation)

    await _expect_violation(
        db_session,
        "ck_messages_desk_message_has_author",
        Message(conversation_id=conversation.id, sender=MessageSender.DESK, body="Hello"),
    )


@pytest.mark.parametrize("sender", [MessageSender.CUSTOMER, MessageSender.BOT])
async def test_customer_and_bot_messages_have_no_staff_author(
    db_session: AsyncSession, sender: MessageSender
) -> None:
    case = await _saved_case(db_session)
    user = make_ops_user()
    conversation = Conversation(case_id=case.id)
    await _add(db_session, user, conversation)

    await _expect_violation(
        db_session,
        "ck_messages_author_only_for_staff",
        Message(conversation_id=conversation.id, sender=sender, body="Hi", author_id=user.id),
    )


async def test_a_new_conversation_has_its_last_activity_time(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    # Raw SQL: the server default must fill it (the desk list sorts on it).
    row = (
        await db_session.execute(
            text(
                "INSERT INTO conversations (case_id) VALUES (:case_id) "
                "RETURNING last_message_at = created_at"
            ),
            {"case_id": case.id},
        )
    ).one()

    assert row[0] is True


# ---------- tms_actions: the double-booking guard ----------


async def test_idempotency_key_is_unique(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    other = await _saved_case(db_session)
    await _add(db_session, _action(case.id, "key-1", action_type=TmsActionType.OPT_OUT))

    await _expect_violation(
        db_session,
        "uq_tms_actions_idempotency_key",
        _action(other.id, "key-1", action_type=TmsActionType.OPT_OUT),
    )


@pytest.mark.parametrize("first_status", [TmsActionStatus.PENDING, TmsActionStatus.SUCCEEDED])
async def test_second_live_reattempt_for_a_case_is_rejected(
    db_session: AsyncSession, first_status: TmsActionStatus
) -> None:
    case = await _saved_case(db_session)
    await _add(db_session, _action(case.id, "key-1", status=first_status))

    await _expect_violation(
        db_session, "uq_tms_actions_live_reattempt_per_case", _action(case.id, "key-2")
    )


async def test_failed_reattempt_does_not_block_a_new_one(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    await _add(db_session, _action(case.id, "key-1", status=TmsActionStatus.FAILED))

    await _add(db_session, _action(case.id, "key-2"))


async def test_reattempt_rule_ignores_other_action_types(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)

    await _add(
        db_session,
        _action(case.id, "key-1"),
        _action(case.id, "key-2", action_type=TmsActionType.ADDRESS_UPDATE),
    )


async def test_attempt_count_cannot_be_negative(db_session: AsyncSession) -> None:
    case = await _saved_case(db_session)
    action = _action(case.id, "key-1")
    action.attempts = -1

    await _expect_violation(db_session, "ck_tms_actions_attempts_not_negative", action)


# ---------- suppressions (opt-out list) ----------


async def test_suppression_list_holds_each_phone_hash_once(db_session: AsyncSession) -> None:
    phone_hash = synthetic_phone_hash(900_001)
    await _add(db_session, Suppression(phone_hash=phone_hash))

    await _expect_violation(
        db_session, "uq_suppressions_phone_hash", Suppression(phone_hash=phone_hash)
    )


async def test_suppression_list_rejects_raw_phone_numbers(db_session: AsyncSession) -> None:
    await _expect_violation(
        db_session, "ck_suppressions_phone_hash_is_hmac", Suppression(phone_hash=RAW_PHONE)
    )
