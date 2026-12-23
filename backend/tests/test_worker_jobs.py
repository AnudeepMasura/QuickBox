"""The worker's job list: what runs, and how often."""

from collections.abc import Callable

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.workers.jobs import (
    NO_REPLY_INTERVAL_SECONDS,
    OUTREACH_INTERVAL_SECONDS,
    build_jobs,
)
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client


def intervals(settings: Settings) -> dict[str, float]:
    jobs = build_jobs(
        settings,
        sessions=async_sessionmaker(),
        tms=make_client(FakeTms(), FakeLimiter(), Recorder()),
    )
    return {job.name: job.interval_seconds for job in jobs}


def test_the_worker_polls_contacts_and_sweeps(make_settings: Callable[..., Settings]) -> None:
    assert intervals(make_settings()) == {
        "ndr-feed": 60.0,
        "outreach": OUTREACH_INTERVAL_SECONDS,
        "no-reply": NO_REPLY_INTERVAL_SECONDS,
    }


def test_outreach_runs_often_enough_for_the_30_minute_promise() -> None:
    # R-01: poll (≤ 60 s) + outreach must stay far below 30 minutes.
    assert OUTREACH_INTERVAL_SECONDS <= 60


def test_the_poll_interval_comes_from_settings(make_settings: Callable[..., Settings]) -> None:
    assert intervals(make_settings(ndr_poll_interval_seconds=30))["ndr-feed"] == 30.0
