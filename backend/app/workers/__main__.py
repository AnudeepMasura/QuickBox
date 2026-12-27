"""Background worker: `python -m app.workers` (Compose service `worker`).

Finds NDRs, opens conversations, runs the no-reply sweep and recovers
conversations a crash left half-handled (app/workers/jobs.py).
SIGTERM / SIGINT stop it cleanly: runs in progress finish first. Windows has no
signal handlers in asyncio, so there Ctrl+C simply cancels it (development only).
"""

import logging
import signal
from contextlib import AsyncExitStack

import anyio

from app.core.config import DEPLOYED_ENVIRONMENTS, get_settings
from app.core.database import create_db_engine, create_lock_engine, create_session_factory
from app.core.logging import configure_logging
from app.core.redis_client import create_redis_client
from app.services.runtime_clients import open_runtime_clients
from app.workers.jobs import build_jobs
from app.workers.runner import run_jobs

logger = logging.getLogger("app.workers")


async def _stop_on_signal(stop: anyio.Event) -> None:
    try:
        with anyio.open_signal_receiver(signal.SIGTERM, signal.SIGINT) as signals:
            async for _ in signals:
                logger.info("worker stopping: letting the runs in progress finish")
                stop.set()
                return
    except NotImplementedError:
        await anyio.sleep_forever()  # Windows: Ctrl+C cancels the whole worker instead


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.app_env in DEPLOYED_ENVIRONMENTS)
    async with AsyncExitStack() as cleanup:
        engine = create_db_engine(settings)
        cleanup.push_async_callback(engine.dispose)
        lock_engine = create_lock_engine(settings)
        cleanup.push_async_callback(lock_engine.dispose)
        redis = create_redis_client(settings)
        cleanup.push_async_callback(redis.aclose)
        sessions = create_session_factory(engine)
        clients = await cleanup.enter_async_context(open_runtime_clients(settings, redis, sessions))
        jobs = build_jobs(
            settings,
            sessions=sessions,
            lock_engine=lock_engine,
            tms=clients.tms,
            llm=clients.llm,
            tenants=clients.tenants,
        )
        stop = anyio.Event()
        logger.info(
            "worker started",
            extra={"jobs": [job.name for job in jobs], "llm_configured": clients.llm is not None},
        )
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(_stop_on_signal, stop)
            await run_jobs(jobs, lock_engine, stop)
            tasks.cancel_scope.cancel()  # jobs done; the signal watcher may still wait


if __name__ == "__main__":
    anyio.run(main)
