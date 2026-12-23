import json
import logging
import sys

from app.core.logging import ConsoleFormatter, JsonFormatter, request_id_var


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


def test_console_formatter_appends_extra_fields_as_key_values() -> None:
    line = ConsoleFormatter("%(levelname)s %(message)s").format(_record("x", check="redis"))

    assert line == "INFO x check=redis"


def test_drops_uvicorns_ansi_coloured_duplicate_message() -> None:
    # uvicorn passes a terminal-coloured copy of each message as extra["color_message"].
    record = _record("Started server", color_message="Started \x1b[36mserver\x1b[0m")

    assert "color_message" not in json.loads(JsonFormatter().format(record))
    assert ConsoleFormatter("%(message)s").format(record) == "Started server"
