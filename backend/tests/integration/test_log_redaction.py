"""A real PostgreSQL error, rendered the way our logs render it.

Postgres' DETAIL text quotes row values ("Failing row contains (...)"), and the
driver exception carrying it is chained under SQLAlchemy's error, so a plain
logged traceback leaks customer data. This proves the hazard is real and that
the log formatter removes it.
"""

import traceback
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import JsonFormatter
from app.models.enums import CaseStatus
from tests.factories import make_case

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SYNTHETIC_NAME = "Synthetic Person Zeta"


async def test_logged_database_error_contains_no_row_values(db_session: AsyncSession) -> None:
    # Violates ck_ndr_cases_outcome_iff_closed (closed without an outcome).
    db_session.add(
        make_case(
            customer_name=SYNTHETIC_NAME,
            status=CaseStatus.CLOSED,
            closed_at=datetime(2026, 12, 23, 9, 0, tzinfo=UTC),
        )
    )
    with pytest.raises(IntegrityError) as caught:
        await db_session.flush()
    error = caught.value

    plain = "".join(traceback.format_exception(error))
    logged = JsonFormatter().formatException((type(error), error, error.__traceback__))

    assert SYNTHETIC_NAME in plain, "precondition: an unredacted traceback leaks the name"
    assert "[parameters:" not in plain, "engine options must hide bound parameters"
    assert SYNTHETIC_NAME not in logged
    assert "constraint_name=ck_ndr_cases_outcome_iff_closed" in logged
