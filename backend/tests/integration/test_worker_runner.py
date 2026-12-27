"""Worker runtime: periodic jobs, one running instance per job, never killed by one failure."""

import uuid

import anyio
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.locks import LockNamespace, advisory_lock
from app.workers.embedded import embedded_worker
from app.workers.runner import PeriodicJob, run_job_once, run_periodically

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


class CountingJob:
    def __init__(
        self, *, fail_first: int = 0, stop: anyio.Event | None = None, stop_after: int = 1
    ) -> None:
        self.runs = 0
        self.fail_first = fail_first
        self.stop = stop
        self.stop_after = stop_after

    async def __call__(self) -> None:
        self.runs += 1
        if self.stop is not None and self.runs >= self.stop_after:
            self.stop.set()
        if self.runs <= self.fail_first:
            raise RuntimeError("job failed")


def job(run: CountingJob, interval: float = 0.01) -> PeriodicJob:
    # Job names are database-wide lock keys: never reuse a real one in tests.
    return PeriodicJob(name=f"test-{uuid.uuid4()}", interval_seconds=interval, run=run)


async def test_a_job_runs_when_no_one_else_is_running_it(db_engine: AsyncEngine) -> None:
    counter = CountingJob()

    assert await run_job_once(job(counter), db_engine) is True
    assert counter.runs == 1


async def test_a_job_another_worker_is_running_is_skipped(db_engine: AsyncEngine) -> None:
    counter = CountingJob()
    the_job = job(counter)

    async with advisory_lock(db_engine, LockNamespace.WORKER_JOB, the_job.name) as held:
        assert held
        assert await run_job_once(the_job, db_engine) is False

    assert counter.runs == 0


async def test_embedded_and_standalone_workers_share_the_same_job_lock(
    db_engine: AsyncEngine,
) -> None:
    started, release = anyio.Event(), anyio.Event()

    async def hold_job() -> None:
        started.set()
        await release.wait()

    shared = PeriodicJob(name=f"test-{uuid.uuid4()}", interval_seconds=3600, run=hold_job)
    with anyio.fail_after(5):
        async with embedded_worker([shared], db_engine):
            await started.wait()
            assert await run_job_once(shared, db_engine) is False
            release.set()


async def test_a_failing_run_is_logged_and_the_loop_goes_on(
    db_engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    stop = anyio.Event()
    counter = CountingJob(fail_first=2, stop=stop, stop_after=3)

    with anyio.fail_after(5):
        await run_periodically(job(counter), db_engine, stop)

    assert counter.runs == 3
    failures = [r for r in caplog.records if r.name == "app.workers.runner" and r.exc_info]
    # Reported as the job's failure, not as a lock problem: ops would look elsewhere.
    assert [r.getMessage() for r in failures] == ["worker job failed"] * 2


async def test_stopping_does_not_wait_for_the_interval(db_engine: AsyncEngine) -> None:
    stop = anyio.Event()
    counter = CountingJob(stop=stop, stop_after=1)

    with anyio.fail_after(5):  # the interval is an hour
        await run_periodically(job(counter, interval=3600), db_engine, stop)

    assert counter.runs == 1


async def test_an_unreachable_database_skips_the_run_instead_of_crashing() -> None:
    # Port 1: nothing listens there, so the connection is refused at once.
    down = create_async_engine(
        "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none", poolclass=NullPool
    )
    counter = CountingJob()
    try:
        assert await run_job_once(job(counter), down) is False
    finally:
        await down.dispose()

    assert counter.runs == 0
