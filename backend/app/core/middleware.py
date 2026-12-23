"""Per-request context: a request id on every response and log line, plus one
safe access-log line per request.

Written as plain ASGI middleware rather than BaseHTTPMiddleware, which wraps
the app in an extra task and breaks contextvars and streaming responses.
"""

import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var

logger = logging.getLogger("app.access")

REQUEST_ID_HEADER = "X-Request-ID"
# Client-supplied ids are written to logs; a strict charset and length stops
# them from forging log lines or bloating log storage.
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
# Container probes hit these every few seconds; at INFO they drown real traffic.
_PROBE_PATHS = frozenset({"/health", "/api/v1/health"})
_SERVER_ERROR = 500


def _resolve_request_id(candidate: str | None) -> str:
    if candidate and _SAFE_REQUEST_ID.fullmatch(candidate):
        return candidate
    return uuid4().hex


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _resolve_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        # Exception handlers run outside this middleware; they read the id from
        # request.state, which is backed by scope["state"].
        scope.setdefault("state", {})["request_id"] = request_id
        token = request_id_var.set(request_id)
        started = perf_counter()
        status_code = _SERVER_ERROR

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            # Logged here, while the request id is still in context; the 500
            # handler that runs after this only builds the response.
            logger.exception(
                "unhandled error", extra={"method": scope["method"], "path": scope["path"]}
            )
            raise
        finally:
            quiet = scope["path"] in _PROBE_PATHS and status_code < _SERVER_ERROR
            logger.log(
                logging.DEBUG if quiet else logging.INFO,
                "request completed",
                extra={
                    "method": scope["method"],
                    # Path only: query strings can carry phone numbers or AWBs.
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                },
            )
            request_id_var.reset(token)
