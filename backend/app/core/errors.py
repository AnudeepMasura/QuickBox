"""Centralized exception handling.

Every error leaves the API in one envelope:
    {"error": {"code": str, "message": str, "request_id": str | None, "details"?: [...]}}
so clients branch on `code`, never on free-text messages.
"""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.middleware import REQUEST_ID_HEADER

VALIDATION_ERROR_STATUS = 422
INTERNAL_ERROR_STATUS = 500


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _error_body(
    code: str, message: str, request_id: str | None, details: Any = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
    if details is not None:
        error["details"] = details
    return {"error": error}


class CodedHTTPException(StarletteHTTPException):
    """An HTTP error with its own `code`, when the status alone is ambiguous.

    Two 409s can mean different things to a client ("busy, try again" vs "take it
    over first"); the code tells them apart.
    """

    def __init__(
        self, status_code: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status_code, message, headers=headers)
        self.code = code


# Python 3.13 renamed some phrases ("Request Entity Too Large" is now "Content Too
# Large"): a code clients branch on must not change with the interpreter.
_STABLE_CODES = {413: "content_too_large"}


def _code_for_status(status_code: int) -> str:
    if status_code in _STABLE_CODES:
        return _STABLE_CODES[status_code]
    try:
        phrase = HTTPStatus(status_code).phrase
    except ValueError:
        return "http_error"
    return phrase.lower().replace(" ", "_").replace("-", "_")


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc.detail, str):
        message, details = exc.detail, None
    else:
        message, details = HTTPStatus(exc.status_code).phrase, exc.detail
    code = exc.code if isinstance(exc, CodedHTTPException) else _code_for_status(exc.status_code)
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_body(code, message, _request_id(request), details),
        headers=exc.headers,
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Pydantic's raw errors include the rejected `input`, which may be a phone
    # number or address. Return only where and why it failed.
    details = [
        {"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]} for err in exc.errors()
    ]
    return JSONResponse(
        status_code=VALIDATION_ERROR_STATUS,
        content=_error_body(
            "validation_error", "Request validation failed", _request_id(request), details
        ),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # RequestContextMiddleware has already logged the traceback with the request
    # id. This handler runs outside every middleware, so it re-attaches the request
    # id and the security headers itself.
    request_id = _request_id(request)
    headers = dict(getattr(request.app.state, "security_headers", {}))
    if request_id:
        headers[REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=INTERNAL_ERROR_STATUS,
        content=_error_body("internal_error", "Internal server error", request_id),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
