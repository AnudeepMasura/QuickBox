"""HTTP client for the Dellivery TMS.

Behaviour, and the observation behind each rule (docs/03-tms-api.md):

- Every attempt, retries included, takes a slot from the shared rate limiter:
  the TMS counts 5xx answers toward its 30-per-window limit.
- 5xx, timeouts and network errors are retried with exponential backoff and
  full jitter ("The service is flaky; retry 5xx").
- 429: the limiter is paused for Retry-After, so every caller backs off, not
  just this one; the next acquire() does the waiting.
- 401/403 raise TmsConfigurationError at once: a key problem, retryable once fixed.
- Any other 4xx raises TmsRejectedError at once: the same request fails again.
- Writes always carry the caller's Idempotency-Key, and a retry re-sends the same
  key and body. A write answered for a different AWB means the key was already
  used for another shipment (OBS: the TMS replays, writes nothing) → TmsProtocolError.
- No raise_for_status(): its message contains the full URL (AWB, pincode).
- Phase 15: an evaluator's sandbox tenant has its own key. Its client sends that key on
  every request (`api_key`) through a shared pool that has no key of its own
  (`TmsTenantPool`), and takes slots from that key's own limiter bucket: the TMS limits
  each key separately.
"""

import asyncio
import logging
import math
import random
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypeVar

import httpx2
from pydantic import BaseModel, Field, SecretStr, ValidationError
from redis.asyncio import Redis

from app.core.config import Settings
from app.integrations.tms.errors import (
    TmsConfigurationError,
    TmsProtocolError,
    TmsRejectedError,
    TmsTransientError,
)
from app.integrations.tms.rate_limiter import (
    Priority,
    RateLimiter,
    RedisRateLimiter,
    rate_limit_bucket,
)
from app.integrations.tms.schemas import (
    PINCODE_PATTERN,
    NdrPage,
    PincodeCheck,
    Shipment,
    ShipmentState,
    TmsNdr,
    TmsWriteRequest,
)

logger = logging.getLogger(__name__)

NdrStatus = Literal["open", "closed"]
NDR_PAGE_SIZE = 50  # DOC default
RATE_WINDOW_SECONDS = 60.0  # DOC: "per minute"

# OBS: seed AWBs look like AAA9A99999999, sandbox ones are 12 random letters and
# digits. The AWB goes into the URL path, so nothing else may pass.
_AWB_PATTERN = re.compile(r"[A-Za-z0-9]{1,64}")
_PINCODE_PATTERN = re.compile(PINCODE_PATTERN)

BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 8.0
DEFAULT_RETRY_AFTER_SECONDS = RATE_WINDOW_SECONDS
# A broken or hostile header must not freeze every caller for hours.
MAX_RETRY_AFTER_SECONDS = 120.0

HTTP_OK_MIN = 200
HTTP_REDIRECT_MIN = 300
HTTP_CLIENT_ERROR_MIN = 400
HTTP_AUTH_FAILURES = frozenset({401, 403})
HTTP_NOT_FOUND = 404
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR_MIN = 500

ModelT = TypeVar("ModelT", bound=BaseModel)


class _ErrorDetail(BaseModel):
    # Only well-formed codes survive: the code is stored and logged, and a
    # free-text value could carry customer data.
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")


class _ErrorEnvelope(BaseModel):
    error: _ErrorDetail


class TmsClient:
    def __init__(
        self,
        http: httpx2.AsyncClient,
        limiter: RateLimiter,
        *,
        max_attempts: int,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
        api_key: SecretStr | None = None,
    ) -> None:
        """`api_key`: sent on every request, for a client on a pool without a default key."""
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._http = http
        self._limiter = limiter
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._jitter = jitter
        self._api_key = api_key

    async def aclose(self) -> None:
        await self._http.aclose()

    # ---------- reads ----------

    async def list_ndrs(
        self, *, status: NdrStatus, page: int, per_page: int = NDR_PAGE_SIZE
    ) -> NdrPage:
        return await self._call(
            "GET",
            "/v1/ndr",
            label="GET /v1/ndr",
            priority=Priority.LOW,
            model=NdrPage,
            params={"status": status, "page": page, "per_page": per_page},
        )

    async def find_ndr(self, awb: str) -> TmsNdr | None:
        """The NDR of one shipment, open or closed (DOC + OBS: `?awb=`), or None.

        Only an item for this very AWB counts: were the filter ever ignored, the first
        page of the feed would come back, and its first NDR is someone else's.
        """
        try:
            page = await self._call(
                "GET",
                "/v1/ndr",
                label="GET /v1/ndr?awb=",
                priority=Priority.HIGH,
                model=NdrPage,
                params={"awb": _checked_awb(awb)},
            )
        except TmsRejectedError as error:
            if error.status_code == HTTP_NOT_FOUND:
                return None
            raise
        found = next((ndr for ndr in page.data if ndr.awb == awb), None)
        if found is None and page.skipped:
            # Dropped as malformed: maybe the one asked for. Never guess.
            raise TmsProtocolError("TMS NDR did not match the observed shape")
        return found

    async def get_shipment(self, awb: str) -> Shipment:
        return await self._call(
            "GET",
            f"/v1/shipments/{_checked_awb(awb)}",
            label="GET /v1/shipments/{awb}",
            priority=Priority.HIGH,
            model=Shipment,
        )

    async def check_pincode(self, pincode: str) -> PincodeCheck:
        if not _PINCODE_PATTERN.fullmatch(pincode):
            raise ValueError("pincode must be 6 ASCII digits")
        return await self._call(
            "GET",
            f"/v1/pincodes/{pincode}",
            label="GET /v1/pincodes/{pincode}",
            priority=Priority.HIGH,
            model=PincodeCheck,
        )

    # ---------- writes ----------

    async def write(
        self, awb: str, request: TmsWriteRequest, *, idempotency_key: str
    ) -> ShipmentState:
        if not idempotency_key:
            raise ValueError("every TMS write needs an idempotency key")
        state = await self._call(
            "POST",
            f"/v1/shipments/{_checked_awb(awb)}/{request.endpoint}",
            label=f"POST /v1/shipments/{{awb}}/{request.endpoint}",
            priority=Priority.HIGH,
            model=ShipmentState,
            json=request.payload(),
            headers={"Idempotency-Key": idempotency_key},
        )
        if state.awb != awb:
            raise TmsProtocolError(
                "TMS answered for a different shipment: the idempotency key was used before"
            )
        return state

    # ---------- transport ----------

    async def _call(
        self,
        method: str,
        path: str,
        *,
        label: str,
        priority: Priority,
        model: type[ModelT],
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> ModelT:
        if self._api_key is not None:
            headers = {
                **(headers or {}),
                "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            }
        attempt = 1
        while True:
            await self._limiter.acquire(priority)
            cause: Exception | None = None
            try:
                response = await self._http.request(
                    method, path, params=params, json=json, headers=headers
                )
            except httpx2.TimeoutException as error:
                failure = TmsTransientError(f"TMS request timed out ({type(error).__name__})")
                cause = error
            except httpx2.TransportError as error:
                failure = TmsTransientError(f"TMS unreachable ({type(error).__name__})")
                cause = error
            except httpx2.HTTPError as error:
                # Not the network (e.g. an undecodable body): retrying won't help.
                raise TmsProtocolError(f"TMS call failed ({type(error).__name__})") from error
            else:
                failure = await self._classify(response)
                if failure is None:
                    return _parse(response, model)

            if attempt >= self._max_attempts:
                raise failure from cause
            # After a 429 the paused limiter does the waiting, for every caller.
            delay = 0.0 if failure.status_code == HTTP_TOO_MANY_REQUESTS else self._backoff(attempt)
            logger.warning(
                "TMS call failed, retrying",
                extra={
                    "tms_call": label,
                    "http_status": failure.status_code,
                    "attempt": attempt,
                    "retry_in_seconds": round(delay, 2),
                },
            )
            if delay:
                await self._sleep(delay)
            attempt += 1

    async def _classify(self, response: httpx2.Response) -> TmsTransientError | None:
        """None for a 2xx; a retryable failure; or raises for a final one."""
        status = response.status_code
        if status == HTTP_TOO_MANY_REQUESTS:
            retry_after = _retry_after_seconds(response)
            await self._limiter.pause(retry_after)
            return TmsTransientError(
                "TMS rate limit reached", status_code=status, retry_after=retry_after
            )
        if status in HTTP_AUTH_FAILURES:
            # Retrying with the same key cannot help; fixing the key can.
            raise TmsConfigurationError(
                f"TMS refused our API key: HTTP {status}", status_code=status
            )
        if status >= HTTP_SERVER_ERROR_MIN:
            return TmsTransientError(f"TMS server error: HTTP {status}", status_code=status)
        if status >= HTTP_CLIENT_ERROR_MIN:
            raise TmsRejectedError(status_code=status, code=_error_code(response))
        if not HTTP_OK_MIN <= status < HTTP_REDIRECT_MIN:
            # Redirects are not followed: none is documented or observed.
            raise TmsProtocolError(f"unexpected HTTP {status} from the TMS")
        return None

    def _backoff(self, attempt: int) -> float:
        # Full jitter: callers that failed together do not retry together.
        ceiling = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
        return self._jitter() * ceiling


def _checked_awb(awb: str) -> str:
    if not _AWB_PATTERN.fullmatch(awb):
        raise ValueError("awb must be 1-64 ASCII letters or digits")
    return awb


def _parse(response: httpx2.Response, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate_json(response.content)
    except ValidationError as error:
        # Safe to chain: the response models hide input values in their errors.
        raise TmsProtocolError("TMS response did not match the observed shape") from error


def _error_code(response: httpx2.Response) -> str | None:
    try:
        return _ErrorEnvelope.model_validate_json(response.content).error.code
    except ValidationError:
        return None


def _retry_after_seconds(response: httpx2.Response) -> float:
    # OBS: integer seconds ("Retry-After: 50"). The HTTP-date form was never seen.
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return DEFAULT_RETRY_AFTER_SECONDS
    if not math.isfinite(seconds) or seconds < 0:
        return DEFAULT_RETRY_AFTER_SECONDS
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


def create_tms_client(
    settings: Settings,
    redis: Redis,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,  # tests inject a fake TMS here
) -> TmsClient:
    if settings.tms_api_key is None:
        raise RuntimeError("TMS_API_KEY is not configured")
    http = httpx2.AsyncClient(
        base_url=str(settings.tms_base_url),
        headers={"Authorization": f"Bearer {settings.tms_api_key.get_secret_value()}"},
        timeout=settings.tms_timeout_seconds,
        follow_redirects=False,
        transport=transport,
    )
    limiter = _limiter(settings, redis, settings.tms_api_key)
    return TmsClient(http, limiter, max_attempts=settings.tms_max_attempts)


class TmsTenantPool:
    """Clients for evaluator sandbox tenants (Phase 15): one connection pool, no key of its own.

    Each client sends its tenant's key and uses that key's limiter bucket. The pool owns
    the connections: close the pool, never one of its clients.
    """

    def __init__(self, http: httpx2.AsyncClient, redis: Redis, settings: Settings) -> None:
        self.http = http
        self._redis = redis
        self._settings = settings

    def limiter_for(self, api_key: SecretStr) -> RedisRateLimiter:
        return _limiter(self._settings, self._redis, api_key)

    def client(self, api_key: SecretStr, *, limiter: RateLimiter | None = None) -> TmsClient:
        """`limiter`: tests only; the key's own Redis bucket otherwise."""
        return TmsClient(
            self.http,
            limiter or self.limiter_for(api_key),
            max_attempts=self._settings.tms_max_attempts,
            api_key=api_key,
        )

    async def aclose(self) -> None:
        await self.http.aclose()


def create_tms_tenant_pool(
    settings: Settings,
    redis: Redis,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,  # tests inject a fake TMS here
) -> TmsTenantPool:
    http = httpx2.AsyncClient(
        base_url=str(settings.tms_base_url),
        timeout=settings.tms_timeout_seconds,
        follow_redirects=False,
        transport=transport,
    )
    return TmsTenantPool(http, redis, settings)


def _limiter(settings: Settings, redis: Redis, api_key: SecretStr) -> RedisRateLimiter:
    return RedisRateLimiter(
        redis,
        bucket=rate_limit_bucket(api_key),
        limit=settings.tms_requests_per_minute,
        low_priority_limit=settings.tms_low_priority_requests_per_minute,
        window_seconds=RATE_WINDOW_SECONDS,
        max_wait_seconds=settings.tms_max_wait_seconds,
    )
