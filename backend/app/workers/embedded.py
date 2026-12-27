"""Run the existing worker loops for the lifetime of an API process."""

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workers.runner import PeriodicJob, run_jobs

logger = logging.getLogger(__name__)


@asynccontextmanager
async def embedded_worker(
    jobs: Sequence[PeriodicJob], lock_engine: AsyncEngine
) -> AsyncIterator[None]:
    stop = anyio.Event()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(run_jobs, jobs, lock_engine, stop)
        logger.info("embedded worker started", extra={"jobs": [job.name for job in jobs]})
        try:
            yield
        finally:
            # Wake interval waits and let active jobs finish before clients close.
            stop.set()
    logger.info("embedded worker stopped")
