"""Synthetic demo cases for a local demo or the browser tests: never real customers.

    uv run python -m app.cli.demo_data create   # prints the demo AWBs
    uv run python -m app.cli.demo_data remove

Refuses to run where APP_ENV is staging or production: demo rows never reach a
deployed database. Every demo case carries the NDRDEMO prefix, so `remove` takes
exactly what `create` made, with every row hanging off it. The customers are made
up: a name, the phone hash of a number nobody has, no address.
"""

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import DEPLOYED_ENVIRONMENTS, Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.integrations.tms.schemas import PAYMENT_MODE_COD
from app.models import BrandPolicyRecord, CaseEvent, Conversation, Message, NdrCase, TmsAction
from app.models.enums import Language, ReasonCode
from app.models.suppression import Suppression
from app.repositories.cases import CaseRepository
from app.schemas.cases import NewCase
from app.security.pii import hash_phone
from app.services.outreach import OutreachService

DEMO_NDR_PREFIX = "NDRDEMO"
DEMO_AWB_PREFIX = "AWBDEMO"
DEMO_BRAND = "Demo Brand"
# A fresh NDR: the courier's attempt failed a few minutes ago.
ATTEMPTED_AGO = timedelta(minutes=15)
# Exit code when APP_ENV is a deployed environment.
REFUSED = 2


@dataclass(frozen=True)
class DemoCase:
    language: Language
    city: str
    reason: ReasonCode
    remark: str
    cod_amount_inr: int


# One per opening language the desk sees most: English, Hindi, Tamil.
DEMO_CASES = (
    DemoCase(Language.EN, "Pune", ReasonCode.CUSTOMER_NOT_REACHABLE, "No answer at the door", 899),
    DemoCase(Language.HI, "Lucknow", ReasonCode.COD_NOT_READY, "Cash not ready", 1437),
    DemoCase(Language.TA, "Chennai", ReasonCode.ADDRESS_ISSUE, "House not found", 649),
)


def _new_case(n: int, demo: DemoCase, *, pii_hash_key: SecretStr, now: datetime) -> NewCase:
    return NewCase(
        tms_ndr_id=f"{DEMO_NDR_PREFIX}{n:06d}",
        awb=f"{DEMO_AWB_PREFIX}{n:08d}",
        brand=DEMO_BRAND,
        reason_code=demo.reason,
        courier_remark=demo.remark,
        attempt_no=1,
        attempted_at=now - ATTEMPTED_AGO,
        payment_mode=PAYMENT_MODE_COD,
        cod_amount_inr=demo.cod_amount_inr,
        city=demo.city,
        preferred_language=demo.language,
        customer_name=f"Demo Customer {n}",
        # Ten zeros and a digit: a number no customer has.
        customer_phone_hash=hash_phone(f"{n:010d}", pii_hash_key),
    )


async def create_demo(
    sessions: async_sessionmaker[AsyncSession], *, pii_hash_key: SecretStr, now: datetime
) -> list[str]:
    """Add the demo cases (once) and open their conversations. Returns their AWBs."""
    case_ids: list[uuid.UUID] = []
    awbs: list[str] = []
    async with sessions.begin() as session:
        cases = CaseRepository(session)
        for n, demo in enumerate(DEMO_CASES, start=1):
            new_case = _new_case(n, demo, pii_hash_key=pii_hash_key, now=now)
            case, _ = await cases.add_if_new(new_case)
            case_ids.append(case.id)
            awbs.append(new_case.awb)
    # Only these: outreach's own job would contact every pending case the feed brought.
    await OutreachService(sessions).open_for(case_ids)
    return awbs


async def remove_demo(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Delete every demo case and the rows hanging off it. Returns how many cases went."""
    demo = select(NdrCase.id).where(NdrCase.tms_ndr_id.startswith(DEMO_NDR_PREFIX))
    conversations = select(Conversation.id).where(Conversation.case_id.in_(demo))
    async with sessions.begin() as session:
        await session.execute(delete(Message).where(Message.conversation_id.in_(conversations)))
        await session.execute(delete(Conversation).where(Conversation.case_id.in_(demo)))
        await session.execute(delete(TmsAction).where(TmsAction.case_id.in_(demo)))
        await session.execute(delete(CaseEvent).where(CaseEvent.case_id.in_(demo)))
        # A demo opt-out names a demo phone hash only: no real customer's STOP goes.
        await session.execute(delete(Suppression).where(Suppression.source_case_id.in_(demo)))
        # A policy set for the synthetic brand during a demo goes too (Phase 20).
        await session.execute(
            delete(BrandPolicyRecord).where(BrandPolicyRecord.brand == DEMO_BRAND)
        )
        removed = await session.execute(
            delete(NdrCase)
            .where(NdrCase.tms_ndr_id.startswith(DEMO_NDR_PREFIX))
            .returning(NdrCase.id)
        )
        return len(removed.all())


async def _create(settings: Settings) -> list[str]:
    engine = create_db_engine(settings)
    try:
        return await create_demo(
            create_session_factory(engine),
            pii_hash_key=settings.pii_hash_key,
            now=datetime.now(UTC),
        )
    finally:
        await engine.dispose()


async def _remove(settings: Settings) -> int:
    engine = create_db_engine(settings)
    try:
        return await remove_demo(create_session_factory(engine))
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Add or remove synthetic demo cases.")
    parser.add_argument("command", choices=["create", "remove"])
    return parser


def main(argv: list[str] | None = None, *, settings: Settings | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = settings or get_settings()
    if settings.app_env in DEPLOYED_ENVIRONMENTS:
        print(
            f"error: APP_ENV is {settings.app_env}: demo cases are for local use only",
            file=sys.stderr,
        )
        return REFUSED
    if args.command == "create":
        for awb in asyncio.run(_create(settings)):
            print(awb)
    else:
        print(f"demo cases removed: {asyncio.run(_remove(settings))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
