"""Runs background jobs on fixed intervals.

- One running instance per job across all worker processes: each run holds a
  Postgres advisory lock named after the job. A second worker simply skips the
  run (safe, if wasteful: run one worker).
- A failing run is logged and the loop goes on; a worker that dies on the first
  database blip would leave NDR customers uncontacted (R-01).
- Stopping waits for the run in progress to finish, never cuts one in half.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.locks import LockNamespace, advisory_lock

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PeriodicJob:
    name: str
    interval_seconds: float
    run: Callable[[], Awaitable[object]]


async def run_job_once(job: PeriodicJob, lock_engine: AsyncEngine) -> bool:
    """Run the job unless another worker is running it. True if it ran here."""
    try:
        async with advisory_lock(lock_engine, LockNamespace.WORKER_JOB, job.name) as held:
            if not held:
                return False
            try:
                await job.run()
            except Exception:
                logger.exception("worker job failed", extra={"job": job.name})
            return True
    except Exception:
        # The lock itself failed (database down): skip this run, try next interval.
        logger.exception("worker job skipped: lock unavailable", extra={"job": job.name})
        return False


async def run_periodically(job: PeriodicJob, lock_engine: AsyncEngine, stop: anyio.Event) -> None:
    while not stop.is_set():
        await run_job_once(job, lock_engine)
        with anyio.move_on_after(job.interval_seconds):
            await stop.wait()


async def run_jobs(
    jobs: Sequence[PeriodicJob], lock_engine: AsyncEngine, stop: anyio.Event
) -> None:
    async with anyio.create_task_group() as tasks:
        for job in jobs:
            tasks.start_soon(run_periodically, job, lock_engine, stop)
