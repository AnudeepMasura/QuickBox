"""TMS errors.

Messages are fixed text plus HTTP status and the TMS error *code* only: never a
URL (it carries AWBs and pincodes), a request or response body, or the TMS's own
message text.
"""


class TmsError(Exception):
    """Base class for every TMS failure."""


class TmsTransientError(TmsError):
    """Temporary (5xx, 429, timeout, network, local rate limit): try again later.

    Writes are safe to retry only with the same Idempotency-Key.
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class TmsConfigurationError(TmsTransientError):
    """401/403: our key is missing, wrong or expired. Not an answer about the request:
    once the key is fixed, the same write must still go through, so it stays retryable."""


class TmsRejectedError(TmsError):
    """The TMS refused the request (4xx other than 429). The same request will fail again."""

    def __init__(self, *, status_code: int, code: str | None) -> None:
        super().__init__(f"TMS rejected the request: HTTP {status_code} {code or 'no error code'}")
        self.status_code = status_code
        self.code = code


class TmsProtocolError(TmsError):
    """The TMS answered something the observed contract does not allow."""
