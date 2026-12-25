import json
import logging
import sys
from collections.abc import Iterator

import httpx
import httpx2
import pytest
from asyncpg.exceptions import CheckViolationError
from google.genai import errors as genai_errors
from langgraph import errors as langgraph_errors
from sqlalchemy.exc import IntegrityError

from app.core.logging import (
    QUIET_LIBRARY_LOGGERS,
    ConsoleFormatter,
    JsonFormatter,
    configure_logging,
    request_id_var,
)
from app.integrations.tms.errors import TmsTransientError

SYNTHETIC_NAME = "Synthetic Person Zeta"


def _record(msg: str = "hello", **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_formats_record_as_single_line_json_with_extra_fields() -> None:
    line = JsonFormatter().format(_record("health check failed", check="redis"))

    payload = json.loads(line)
    assert "\n" not in line
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["message"] == "health check failed"
    assert payload["check"] == "redis"
    assert "timestamp" in payload


def test_includes_request_id_from_context() -> None:
    token = request_id_var.set("req-123")
    try:
        payload = json.loads(JsonFormatter().format(_record()))
    finally:
        request_id_var.reset(token)

    assert payload["request_id"] == "req-123"


def test_renders_exception_traceback() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        record = _record("failed")
        record.exc_info = sys.exc_info()

    payload = json.loads(JsonFormatter().format(record))

    assert "ValueError: boom" in payload["exception"]


def _database_error_record() -> logging.LogRecord:
    """The chain SQLAlchemy builds over asyncpg: driver error -> IntegrityError.

    Both layers quote row values: Postgres' DETAIL text in the driver error and
    SQLAlchemy's "[parameters: ...]" line.
    """
    try:
        try:
            raise CheckViolationError(f"Failing row contains ({SYNTHETIC_NAME}, 0).")
        except CheckViolationError as driver_error:
            raise IntegrityError(
                "INSERT INTO ndr_cases (customer_name, attempt_no) VALUES ($1, $2)",
                (SYNTHETIC_NAME, 0),
                driver_error,
            ) from driver_error
    except IntegrityError:
        record = _record("unhandled error")
        record.exc_info = sys.exc_info()
    return record


@pytest.mark.parametrize(
    "formatter",
    [JsonFormatter(), ConsoleFormatter("%(message)s")],
    ids=["json", "console"],
)
def test_database_error_details_are_redacted_but_stay_debuggable(
    formatter: logging.Formatter,
) -> None:
    rendered = formatter.format(_database_error_record())

    assert SYNTHETIC_NAME not in rendered
    assert "Traceback (most recent call last)" in rendered
    assert "sqlalchemy.exc.IntegrityError" in rendered
    assert "asyncpg.exceptions.CheckViolationError" in rendered
    assert "sqlstate=23514" in rendered


def test_console_formatter_ignores_traceback_cached_by_another_formatter() -> None:
    # logging caches the rendered traceback on the record (exc_text); a plain
    # formatter on another handler may have filled it with unredacted text.
    record = _database_error_record()
    logging.Formatter().format(record)
    assert record.exc_text is not None
    assert SYNTHETIC_NAME in record.exc_text

    rendered = ConsoleFormatter("%(message)s").format(record)

    assert SYNTHETIC_NAME not in rendered


def test_chained_non_database_exceptions_keep_their_messages() -> None:
    try:
        try:
            raise KeyError("missing-key")
        except KeyError as error:
            raise ValueError("wrapped") from error
    except ValueError:
        record = _record("failed")
        record.exc_info = sys.exc_info()

    rendered = json.loads(JsonFormatter().format(record))["exception"]

    assert "KeyError: 'missing-key'" in rendered
    assert "direct cause of the following exception" in rendered
    assert "ValueError: wrapped" in rendered
    assert rendered.index("KeyError") < rendered.index("ValueError")


def test_console_formatter_appends_extra_fields_as_key_values() -> None:
    line = ConsoleFormatter("%(levelname)s %(message)s").format(_record("x", check="redis"))

    assert line == "INFO x check=redis"


def test_a_line_break_in_an_extra_field_cannot_forge_a_log_line() -> None:
    # The access log records the decoded path: "%0A" in a URL arrives as a newline.
    record = _record("request completed", path="/x\nINFO forged line\r\x1b[2J")

    line = ConsoleFormatter("%(levelname)s %(message)s").format(record)

    assert "\n" not in line and "\r" not in line and "\x1b" not in line
    assert "path=/x\\nINFO forged line\\r\\x1b[2J" in line


def test_drops_uvicorns_ansi_coloured_duplicate_message() -> None:
    # uvicorn passes a terminal-coloured copy of each message as extra["color_message"].
    record = _record("Started server", color_message="Started \x1b[36mserver\x1b[0m")

    assert "color_message" not in json.loads(JsonFormatter().format(record))
    assert ConsoleFormatter("%(message)s").format(record) == "Started server"


# ---------- HTTP client (TMS) ----------

SYNTHETIC_AWB = "TST0A00000099"
SYNTHETIC_URL = f"https://tms.example.test/v1/shipments/{SYNTHETIC_AWB}"


@pytest.mark.parametrize(
    "http_error",
    [httpx2.ConnectError(f"failed to reach {SYNTHETIC_URL}"), httpx2.InvalidURL(SYNTHETIC_URL)],
    ids=["connect-error", "invalid-url"],
)
def test_http_client_error_text_is_redacted_but_the_chain_stays(http_error: Exception) -> None:
    # httpx2 exception messages may quote the request URL: AWBs and pincodes.
    try:
        try:
            raise http_error
        except Exception as error:
            raise TmsTransientError("TMS unreachable (ConnectError)") from error
    except TmsTransientError:
        record = _record("TMS write failed")
        record.exc_info = sys.exc_info()

    rendered = json.loads(JsonFormatter().format(record))["exception"]

    assert SYNTHETIC_AWB not in rendered
    assert f"httpx2.{type(http_error).__name__}" in rendered
    assert "TmsTransientError: TMS unreachable (ConnectError)" in rendered


SYNTHETIC_PINCODE = "560099"


@pytest.mark.parametrize(
    "library_error",
    [
        genai_errors.ClientError(
            400, {"error": {"code": 400, "message": f"bad {SYNTHETIC_PINCODE}", "status": "X"}}
        ),
        httpx.ConnectError(f"failed to reach /pincodes/{SYNTHETIC_PINCODE}"),
        langgraph_errors.InvalidUpdateError(f"bad update {{'pincode': '{SYNTHETIC_PINCODE}'}}"),
    ],
    ids=["gemini", "httpx", "langgraph"],
)
def test_llm_library_error_text_is_redacted(library_error: Exception) -> None:
    # Their messages can echo the prompt, the response or the graph state.
    try:
        raise library_error
    except Exception:
        record = _record("understanding failed")
        record.exc_info = sys.exc_info()

    rendered = json.loads(JsonFormatter().format(record))["exception"]

    assert SYNTHETIC_PINCODE not in rendered
    assert type(library_error).__name__ in rendered


@pytest.fixture
def restore_global_logging() -> Iterator[None]:
    """configure_logging() changes process-wide state; put it back for later tests."""
    names = ("", "uvicorn", "uvicorn.error", "uvicorn.access", *QUIET_LIBRARY_LOGGERS)
    saved = [
        (logger, logger.handlers[:], logger.level, logger.propagate, logger.disabled)
        for logger in (logging.getLogger(name) for name in names)
    ]
    yield
    for logger, handlers, level, propagate, disabled in saved:
        logger.handlers = handlers
        logger.setLevel(level)
        logger.propagate = propagate
        logger.disabled = disabled


@pytest.mark.anyio
@pytest.mark.usefixtures("restore_global_logging")
async def test_http_client_request_lines_never_reach_the_logs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # httpx2 logs "HTTP Request: GET <full url>" at INFO for every call.
    configure_logging("DEBUG", json_logs=True)
    transport = httpx2.MockTransport(lambda request: httpx2.Response(200, json={}))
    async with httpx2.AsyncClient(transport=transport) as client:
        await client.get(SYNTHETIC_URL)

    assert SYNTHETIC_AWB not in capsys.readouterr().out


@pytest.mark.anyio
@pytest.mark.usefixtures("restore_global_logging")
async def test_llm_http_request_lines_never_reach_the_logs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The Gemini SDK and LangSmith use plain httpx, which logs every request URL at INFO.
    configure_logging("DEBUG", json_logs=True)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get(f"https://llm.example.test/{SYNTHETIC_PINCODE}")

    assert SYNTHETIC_PINCODE not in capsys.readouterr().out


@pytest.mark.usefixtures("restore_global_logging")
def test_library_loggers_are_quiet() -> None:
    configure_logging("DEBUG", json_logs=True)

    for name in ("google_genai", "langgraph", "langchain_core", "langsmith"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING
