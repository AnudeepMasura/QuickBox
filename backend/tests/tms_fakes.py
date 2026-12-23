"""Test doubles for the TMS: a scripted fake server and a no-op rate limiter."""

from typing import Any

import httpx2

from app.integrations.tms.client import TmsClient
from app.integrations.tms.rate_limiter import Priority
from tests import tms_payloads as fake

BASE_URL = "https://tms.example.test"

Scripted = httpx2.Response | Exception


class FakeTms:
    """Answers each request with the next scripted response and records the request."""

    def __init__(self, *script: Scripted) -> None:
        self.script = list(script)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if not self.script:
            raise AssertionError(f"unexpected TMS call: {request.method} {request.url.path}")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def calls(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests]


class FakeLimiter:
    def __init__(self) -> None:
        self.acquired: list[Priority] = []
        self.pauses: list[float] = []

    async def acquire(self, priority: Priority) -> None:
        self.acquired.append(priority)

    async def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)


class Recorder:
    """Stands in for asyncio.sleep: records the delays instead of waiting."""

    def __init__(self) -> None:
        self.sleeps: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def make_client(
    tms: FakeTms, limiter: FakeLimiter, sleep: Recorder, *, max_attempts: int = 3
) -> TmsClient:
    http = httpx2.AsyncClient(base_url=BASE_URL, transport=httpx2.MockTransport(tms))
    # jitter=1.0: always the full backoff, so delays are deterministic.
    return TmsClient(http, limiter, max_attempts=max_attempts, sleep=sleep, jitter=lambda: 1.0)


def ok(body: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(200, json=body)


def err(
    status: int, code: str = "INTERNAL", headers: dict[str, str] | None = None
) -> httpx2.Response:
    return httpx2.Response(status, json=fake.error(code), headers=headers)


def connect_error() -> Exception:
    return httpx2.ConnectError(f"cannot reach {BASE_URL}/v1/shipments/{fake.SYNTHETIC_AWB}")
