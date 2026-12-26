"""The shipment timeline's storage (Phase 17): events in order, written with the change."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.understanding import Intent, Source
from app.models.enums import CaseEventKind, CaseOutcome, TmsActionType
from app.repositories.case_events import CaseEventRepository
from app.repositories.cases import CaseRepository
from app.repositories.eval_tenants import EvalTenantRepository
from app.schemas.case_events import CaseEventDetail
from app.security.tenant_keys import TenantKeyCipher
from tests.factories import make_new_case, make_ops_user
from tests.tenant_fakes import TENANT_SECRET, new_tenant_key
from tests.timeline import kinds, timeline

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]


async def _case(sessions: Sessions) -> uuid.UUID:
    async with sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(make_new_case())
        return case.id


async def test_events_come_back_in_order_with_the_desk_users_name(db_sessions: Sessions) -> None:
    case_id = await _case(db_sessions)
    user = make_ops_user()
    async with db_sessions.begin() as session:
        session.add(user)
        await session.flush()
        events = CaseEventRepository(session)
        await events.add(
            case_id,
            CaseEventKind.INTENT_UNDERSTOOD,
            CaseEventDetail(intent=Intent.RESCHEDULE, source=Source.RULES),
        )
        await events.add(case_id, CaseEventKind.TAKEN_OVER, actor_id=user.id)

    async with db_sessions() as session:
        listed = await CaseEventRepository(session).for_case(case_id, limit=10)

    assert [event.kind for event in listed] == [
        CaseEventKind.NDR_RECEIVED,
        CaseEventKind.INTENT_UNDERSTOOD,
        CaseEventKind.TAKEN_OVER,
    ]
    assert listed[1].detail == CaseEventDetail(intent=Intent.RESCHEDULE, source=Source.RULES)
    assert (listed[1].actor, listed[2].actor) == (None, user.username)


async def test_the_latest_events_are_kept_when_there_are_too_many(db_sessions: Sessions) -> None:
    case_id = await _case(db_sessions)
    async with db_sessions.begin() as session:
        for _ in range(3):
            await CaseEventRepository(session).add(case_id, CaseEventKind.CUSTOMER_REPLIED)
        await CaseEventRepository(session).add(case_id, CaseEventKind.REMINDER_SENT)

    async with db_sessions() as session:
        listed = await CaseEventRepository(session).for_case(case_id, limit=2)

    assert [event.kind for event in listed] == [
        CaseEventKind.CUSTOMER_REPLIED,
        CaseEventKind.REMINDER_SENT,
    ]


async def test_a_new_case_is_received_once(db_sessions: Sessions) -> None:
    new_case = make_new_case()
    async with db_sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(new_case)
        await CaseRepository(session).add_if_new(new_case)  # polled again

    assert await kinds(db_sessions, case.id) == [CaseEventKind.NDR_RECEIVED]


async def test_an_evaluation_case_is_received_once(db_sessions: Sessions) -> None:
    cipher = TenantKeyCipher(TENANT_SECRET)
    key = new_tenant_key()
    async with db_sessions.begin() as session:
        tenant_id = await EvalTenantRepository(session).add_if_new(
            fingerprint=cipher.fingerprint(key), sealed_key=cipher.seal(key)
        )
        new_case = make_new_case(is_evaluation=True, eval_tenant_id=tenant_id)
        case_id = await CaseRepository(session).open_evaluation_case(new_case)
        assert await CaseRepository(session).open_evaluation_case(new_case) == case_id

    assert await kinds(db_sessions, case_id) == [CaseEventKind.NDR_RECEIVED]


async def test_closing_records_the_outcome_once(db_sessions: Sessions) -> None:
    case_id = await _case(db_sessions)
    user = make_ops_user()
    async with db_sessions.begin() as session:
        session.add(user)
        await session.flush()
        cases = CaseRepository(session)
        assert await cases.close(case_id, CaseOutcome.CLOSED_BY_DESK, actor_id=user.id)
        assert not await cases.close(case_id, CaseOutcome.RTO_REQUESTED)

    assert await timeline(db_sessions, case_id) == [
        (CaseEventKind.NDR_RECEIVED, {}),
        (CaseEventKind.RESOLVED, {"outcome": "closed_by_desk"}),
    ]
    async with db_sessions() as session:
        (_, resolved) = await CaseEventRepository(session).for_case(case_id, limit=10)
    assert resolved.actor == user.username


async def test_a_detail_is_stored_as_its_closed_values_only(db_sessions: Sessions) -> None:
    case_id = await _case(db_sessions)
    async with db_sessions.begin() as session:
        await CaseEventRepository(session).add(
            case_id,
            CaseEventKind.TMS_WRITE_FAILED,
            CaseEventDetail(
                action=TmsActionType.ADDRESS_UPDATE, http_status=422, error_code="BAD_PINCODE"
            ),
        )

    assert (await timeline(db_sessions, case_id))[-1] == (
        CaseEventKind.TMS_WRITE_FAILED,
        {"action": "address_update", "http_status": 422, "error_code": "BAD_PINCODE"},
    )
