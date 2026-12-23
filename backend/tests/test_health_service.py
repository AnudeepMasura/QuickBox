import asyncio

import pytest

from app.services.health import HealthService

pytestmark = pytest.mark.anyio

FAST_TIMEOUT_SECONDS = 0.05


async def passing_check() -> None:
    return None


async def failing_check() -> None:
    raise ConnectionError("could not connect to db-host:5432 as admin password=hunter2")


async def hanging_check() -> None:
    await asyncio.sleep(10)


async def test_reports_ok_when_every_check_passes() -> None:
    service = HealthService(
        {"database": passing_check, "redis": passing_check},
        timeout_seconds=FAST_TIMEOUT_SECONDS,
    )

    report = await service.run()

    assert report.status == "ok"
    assert set(report.checks) == {"database", "redis"}
    assert all(check.status == "ok" and check.error is None for check in report.checks.values())
    assert all(check.latency_ms >= 0 for check in report.checks.values())


async def test_reports_degraded_when_one_check_fails() -> None:
    service = HealthService(
        {"database": passing_check, "redis": failing_check},
        timeout_seconds=FAST_TIMEOUT_SECONDS,
    )

    report = await service.run()

    assert report.status == "degraded"
    assert report.checks["database"].status == "ok"
    assert report.checks["redis"].status == "error"
    assert report.checks["redis"].error == "unavailable"


async def test_reports_timeout_when_a_check_hangs() -> None:
    service = HealthService({"database": hanging_check}, timeout_seconds=FAST_TIMEOUT_SECONDS)

    report = await service.run()

    assert report.status == "degraded"
    assert report.checks["database"].error == "timeout"


async def test_never_leaks_exception_details_into_the_report() -> None:
    service = HealthService({"database": failing_check}, timeout_seconds=FAST_TIMEOUT_SECONDS)

    report = await service.run()

    rendered = report.model_dump_json()
    for leaked in ("hunter2", "db-host", "admin", "ConnectionError"):
        assert leaked not in rendered
