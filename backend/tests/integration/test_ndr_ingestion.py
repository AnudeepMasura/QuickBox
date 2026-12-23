"""NdrIngestionService: feed NDRs become cases exactly once; bad items are skipped."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.schemas import TmsNdr
from app.models import NdrCase
from app.models.enums import CaseStatus
from app.services.ndr_ingestion import IngestResult, NdrIngestionService
from tests import tms_payloads as fake
from tests.factories import TEST_PII_KEY

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]


def ndr(n: int, **overrides: object) -> TmsNdr:
    return TmsNdr.model_validate(
        fake.ndr(ndr_id=f"NDRING{n:04d}", awb=f"AWBING{n:06d}", **overrides)
    )


@pytest.fixture
def service(db_sessions: Sessions) -> NdrIngestionService:
    return NdrIngestionService(db_sessions, pii_hash_key=TEST_PII_KEY)


async def case_count(sessions: Sessions) -> int:
    async with sessions() as session:
        return int(await session.scalar(select(func.count()).select_from(NdrCase)) or 0)


async def test_new_ndrs_become_pending_cases(
    service: NdrIngestionService, db_sessions: Sessions
) -> None:
    result = await service.ingest([ndr(1), ndr(2)])

    assert result == IngestResult(created=2, known=0, skipped=0)
    async with db_sessions() as session:
        statuses = (await session.scalars(select(NdrCase.status))).all()
    assert statuses == [CaseStatus.PENDING, CaseStatus.PENDING]


async def test_an_ndr_seen_again_is_not_a_second_case(
    service: NdrIngestionService, db_sessions: Sessions
) -> None:
    await service.ingest([ndr(1)])

    again = await service.ingest([ndr(1), ndr(2)])

    assert again == IngestResult(created=1, known=1, skipped=0)
    assert await case_count(db_sessions) == 2


async def test_unusable_ndrs_are_skipped_and_the_rest_still_land(
    service: NdrIngestionService, db_sessions: Sessions
) -> None:
    bad_phone = ndr(1, customer={"name": "Test Name", "phone": "12345", "preferred_language": None})
    too_long_brand = ndr(2, brand="B" * 500)

    result = await service.ingest([bad_phone, ndr(3), too_long_brand])

    assert result == IngestResult(created=1, known=0, skipped=2)
    assert await case_count(db_sessions) == 1
