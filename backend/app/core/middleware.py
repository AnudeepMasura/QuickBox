"""Per-request context: a request id on every response and log line, plus one
safe access-log line per request. Security headers on every response.

Written as plain ASGI middleware rather than BaseHTTPMiddleware, which wraps
the app in an extra task and breaks contextvars and streaming responses.
"""

import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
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


# OWASP REST Security Cheat Sheet. Answers carry customer data and session tokens,
# so no cache may keep them, and no page may frame the API.
SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "frame-ancestors 'none'",
}
# Two years. Only where TLS terminates in front of us (staging, production): a
# browser that sees it over plain http in development would ignore it anyway.
HSTS_HEADER = ("Strict-Transport-Security", "max-age=63072000; includeSubDomains")


def security_headers(*, hsts: bool) -> dict[str, str]:
    headers = dict(SECURITY_HEADERS)
    if hsts:
        headers[HSTS_HEADER[0]] = HSTS_HEADER[1]
    return headers


class SecurityHeadersMiddleware:
    """Adds `headers` to every response; a header the route set itself wins."""

    def __init__(self, app: ASGIApp, *, headers: dict[str, str]) -> None:
        self.app = app
        self.headers = headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimitMiddleware:
    """A request body over `max_bytes` is refused (413) when a route reads it.

    FastAPI reads a JSON body before its dependencies check a session or a chat link,
    so without this anyone could make the API read any amount. Raised from receive(),
    the 413 reaches the API's error handler and leaves in the usual envelope. A route
    that never reads its body answers as usual: nothing was read.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        # Compared by length first: int() refuses strings of thousands of digits.
        declared_too_large = declared.isdigit() and (
            len(declared) > len(str(self.max_bytes)) or int(declared) > self.max_bytes
        )
        received = 0

        async def receive_at_most() -> Message:
            nonlocal received
            if declared_too_large:
                raise _body_too_large()
            message = await receive()
            if message["type"] == "http.request":
                # Counted as it arrives: a chunked body declares no length.
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _body_too_large()
            return message

        await self.app(scope, receive_at_most, send)


def _body_too_large() -> StarletteHTTPException:
    return StarletteHTTPException(413, "The request body is too large.")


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
