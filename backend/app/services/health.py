"""Readiness checks for the app's runtime dependencies (Postgres, Redis, ...)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from time import perf_counter

from app.schemas.health import ComponentHealth, HealthReport

logger = logging.getLogger(__name__)

HealthCheck = Callable[[], Awaitable[None]]

# Health probes are polled every few seconds; a dependency slower than this
# is effectively down for request handling, so report it rather than block.
DEFAULT_CHECK_TIMEOUT_SECONDS = 2.0


class HealthService:
    def __init__(
        self,
        checks: Mapping[str, HealthCheck],
        timeout_seconds: float = DEFAULT_CHECK_TIMEOUT_SECONDS,
    ) -> None:
        self._checks = dict(checks)
        self._timeout_seconds = timeout_seconds

    async def run(self) -> HealthReport:
        names = list(self._checks)
        # Run concurrently so total latency is the slowest check, not the sum.
        results = await asyncio.gather(*(self._run_one(name) for name in names))
        checks = dict(zip(names, results, strict=True))
        all_ok = all(result.status == "ok" for result in checks.values())
        return HealthReport(status="ok" if all_ok else "degraded", checks=checks)

    async def _run_one(self, name: str) -> ComponentHealth:
        started = perf_counter()
        try:
            await asyncio.wait_for(self._checks[name](), timeout=self._timeout_seconds)
        except TimeoutError:
            logger.warning("health check timed out", extra={"check": name})
            return ComponentHealth(status="error", latency_ms=_elapsed_ms(started), error="timeout")
        except Exception as exc:
            # Detail goes to server logs only; the public report gets a fixed code.
            logger.warning(
                "health check failed",
                extra={"check": name, "error_type": type(exc).__name__},
            )
            return ComponentHealth(
                status="error", latency_ms=_elapsed_ms(started), error="unavailable"
            )
        return ComponentHealth(status="ok", latency_ms=_elapsed_ms(started))


def _elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)
