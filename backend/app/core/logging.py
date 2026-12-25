"""Structured logging.

JSON lines in deployed environments (machine-parseable by log shippers),
readable key=value lines in development. Every line carries the request id
of the request that produced it, so one request can be traced end to end.

Never pass request bodies, phone numbers, addresses or secrets as log fields.
Tracebacks are rendered with database and HTTP-client error text redacted (see below).
"""

import json
import logging
import re
import sys
import textwrap
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]

# Exceptions from these packages can quote customer data in their message:
# - database: Postgres' DETAIL text ("Failing row contains (...)", "Key (x)=(...)
#   already exists") in the chained driver error, and SQLAlchemy's
#   "[parameters: ...]": customer names, chat text, addresses;
# - HTTP client (TMS calls): the request URL, which carries AWBs and pincodes;
# - LLM stack (google-genai, its httpx, LangGraph): the prompt, the model's
#   answer or the graph state, all of which hold customer messages.
# For these only the class and the driver's schema-level diagnostic fields are
# logged; frames are kept.
_REDACTED_EXCEPTION_PACKAGES = frozenset(
    {"sqlalchemy", "asyncpg", "httpx2", "httpcore2"}
    | {"google", "httpx", "httpcore", "langgraph", "langchain_core", "langsmith"}
)
# Libraries that log request URLs or payloads at INFO/DEBUG.
QUIET_LIBRARY_LOGGERS = (
    "httpx2",
    "httpcore2",
    "httpx",
    "httpcore",
    "google_genai",
    "langgraph",
    "langchain_core",
    "langsmith",
)
_SAFE_DIAGNOSTIC_FIELDS = (
    "sqlstate",
    "schema_name",
    "table_name",
    "column_name",
    "constraint_name",
)
_REDACTED = "<message redacted: may contain customer data>"
_CAUSE_SEPARATOR = "\nThe above exception was the direct cause of the following exception:\n\n"
_CONTEXT_SEPARATOR = "\nDuring handling of the above exception, another exception occurred:\n\n"

CONSOLE_FORMAT = "%(asctime)s %(levelname)-8s %(name)s [%(request_id)s] %(message)s"
_NO_REQUEST_ID = "-"

# Attributes every LogRecord has; anything else was passed via `extra=`.
_STANDARD_RECORD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "request_id",
    # uvicorn duplicates each message with ANSI colour codes; pure noise here.
    "color_message",
}


# A newline in a value (a decoded "%0A" in a path) would start a fake log line in
# console output; JSON logs escape these already.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


def _escaped(value: object) -> str:
    return _CONTROL_CHARACTERS.sub(
        lambda match: match.group().encode("unicode_escape").decode("ascii"), str(value)
    )


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    return {
        key: value
        for key, value in vars(record).items()
        if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_")
    }


def _message_may_hold_customer_data(error: BaseException) -> bool:
    return type(error).__module__.partition(".")[0] in _REDACTED_EXCEPTION_PACKAGES


def _exception_summary(error: BaseException) -> str:
    if not _message_may_hold_customer_data(error):
        return "".join(traceback.format_exception_only(error))
    error_type = f"{type(error).__module__}.{type(error).__qualname__}"
    fields = " ".join(
        f"{name}={value}"
        for name in _SAFE_DIAGNOSTIC_FIELDS
        if (value := getattr(error, name, None))
    )
    return f"{error_type}: {_REDACTED} {fields}".rstrip() + "\n"


def _older_exception(error: BaseException) -> tuple[BaseException | None, str]:
    """The exception Python would print before this one, and the separator line."""
    if error.__cause__ is not None:
        return error.__cause__, _CAUSE_SEPARATOR
    if error.__context__ is not None and not error.__suppress_context__:
        return error.__context__, _CONTEXT_SEPARATOR
    return None, ""


def format_exception_safely(error: BaseException) -> str:
    """Like traceback.format_exception, but database and HTTP-client error text is redacted.

    Keeps chained causes/contexts (oldest first) and exception-group members.
    """
    chain: list[tuple[BaseException, str]] = []  # newest first; separator printed before it
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None:
        seen.add(id(current))
        older, separator = _older_exception(current)
        if older is not None and id(older) in seen:  # cyclic chain: stop here
            older, separator = None, ""
        chain.append((current, separator))
        current = older

    parts: list[str] = []
    for exception, separator in reversed(chain):
        parts.append(separator)
        if exception.__traceback__ is not None:
            parts.append("Traceback (most recent call last):\n")
            parts.extend(traceback.format_tb(exception.__traceback__))
        parts.append(_exception_summary(exception))
        if isinstance(exception, BaseExceptionGroup):
            for index, member in enumerate(exception.exceptions, start=1):
                parts.append(f"+-- sub-exception {index} --\n")
                parts.append(textwrap.indent(format_exception_safely(member), "| ") + "\n")
    return "".join(parts).rstrip("\n")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get() or _NO_REQUEST_ID
        return True


class _RedactingFormatter(logging.Formatter):
    def formatException(self, ei: ExcInfo) -> str:
        error = ei[1]
        return "" if error is None else format_exception_safely(error)


class JsonFormatter(_RedactingFormatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        payload.update(_extra_fields(record))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # default=str: an unexpected extra type must not crash the logging call.
        return json.dumps(payload, default=str)


class ConsoleFormatter(_RedactingFormatter):
    def format(self, record: logging.LogRecord) -> str:
        # logging reuses a traceback cached on the record by whichever formatter
        # ran first; that one may not redact. Always render our own.
        record.exc_text = None
        return super().format(record)

    def formatMessage(self, record: logging.LogRecord) -> str:
        message = super().formatMessage(record)
        extras = _extra_fields(record)
        if not extras:
            return message
        return message + " " + " ".join(f"{key}={_escaped(value)}" for key, value in extras.items())


def configure_logging(level: str, *, json_logs: bool) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_logs else ConsoleFormatter(CONSOLE_FORMAT))
    handler.addFilter(RequestIdFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Route uvicorn's own logs through our formatter instead of its defaults.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True

    # uvicorn's access log prints full URLs including query strings, which can
    # carry phone numbers or AWBs. RequestContextMiddleware logs a safe version.
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.handlers = []
    access_logger.propagate = False
    access_logger.disabled = True

    # The HTTP clients log "HTTP Request: <method> <full url>" at INFO for every
    # call; TMS URLs carry AWBs and pincodes. TmsClient logs its retries with the
    # path template ("/v1/shipments/{awb}") instead.
    for name in QUIET_LIBRARY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
