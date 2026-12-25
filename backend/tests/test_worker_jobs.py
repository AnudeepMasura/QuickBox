"""The worker's job list: what runs, and how often."""

from collections.abc import Callable

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import create_lock_engine
from app.services.conversation import STALE_MESSAGE_AFTER
from app.workers.jobs import (
    CONVERSATION_RECOVERY_INTERVAL_SECONDS,
    NO_REPLY_INTERVAL_SECONDS,
    OUTREACH_INTERVAL_SECONDS,
    RETENTION_INTERVAL_SECONDS,
    build_jobs,
)
from tests.llm_fakes import FakeLlm
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client


def intervals(settings: Settings) -> dict[str, float]:
    jobs = build_jobs(
        settings,
        sessions=async_sessionmaker(),
        lock_engine=create_lock_engine(settings),  # never connects: the jobs are not run
        tms=make_client(FakeTms(), FakeLimiter(), Recorder()),
        llm=FakeLlm(),
    )
    return {job.name: job.interval_seconds for job in jobs}


def test_the_worker_polls_contacts_sweeps_recovers_and_forgets(
    make_settings: Callable[..., Settings],
) -> None:
    assert intervals(make_settings()) == {
        "ndr-feed": 60.0,
        "outreach": OUTREACH_INTERVAL_SECONDS,
        "no-reply": NO_REPLY_INTERVAL_SECONDS,
        "conversation-recovery": CONVERSATION_RECOVERY_INTERVAL_SECONDS,
        "retention": RETENTION_INTERVAL_SECONDS,
    }


def test_a_stranded_message_is_picked_up_within_a_few_minutes() -> None:
    # A crash mid-message: stale after 2 minutes, then at most one more interval.
    assert STALE_MESSAGE_AFTER.total_seconds() + CONVERSATION_RECOVERY_INTERVAL_SECONDS <= 5 * 60


def test_outreach_runs_often_enough_for_the_30_minute_promise() -> None:
    # R-01: poll (≤ 60 s) + outreach must stay far below 30 minutes.
    assert OUTREACH_INTERVAL_SECONDS <= 60


def test_the_poll_interval_comes_from_settings(make_settings: Callable[..., Settings]) -> None:
    assert intervals(make_settings(ndr_poll_interval_seconds=30))["ndr-feed"] == 30.0
