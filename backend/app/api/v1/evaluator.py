"""Evaluator endpoints (Phase 10, docs/13-evaluator-api.md). HTTP only: logic is in
EvaluatorService.

Our own proposal: no source defines the challenge's evaluator contract. Mounted only
when ENABLE_EVAL_ENDPOINTS is on (main.py), and every route needs EVAL_API_KEY as a
bearer token (tests/test_route_guards.py). Paths carry our case ids, never an AWB:
the access log records paths.
"""

import hmac
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import EvaluatorServiceDep, OpsMetricsServiceDep, SettingsDep
from app.core.errors import CodedHTTPException
from app.integrations.tms.schemas import TmsNdr
from app.schemas.evaluator import EvalCaseOut, EvalMessageIn
from app.schemas.ops import OpsMetrics
from app.services.customer_chat import ChatRateLimitedError
from app.services.evaluator import (
    EvalCaseNotFoundError,
    NdrNotAcceptedError,
    NdrNotAvailableError,
    NoConversationError,
)

# Its own scheme name: the ops sign-in already uses HTTPBearer's default one.
_bearer = HTTPBearer(auto_error=False, scheme_name="EvaluatorKey", description="EVAL_API_KEY")


async def require_eval_key(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: SettingsDep,
) -> None:
    expected = settings.eval_api_key  # Settings refuse these routes without one
    given = credentials.credentials if credentials else ""
    # Constant time, and on bytes: compare_digest refuses a non-ASCII str.
    if expected is None or not hmac.compare_digest(
        given.encode(), expected.get_secret_value().encode()
    ):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "A valid evaluator key is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


router = APIRouter(prefix="/eval", tags=["evaluator"], dependencies=[Depends(require_eval_key)])


@router.post(
    "/ndr-events",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"description": "This NDR id is the evaluator's case already"}},
)
async def submit_ndr(
    ndr: TmsNdr, evaluator: EvaluatorServiceDep, response: Response
) -> EvalCaseOut:
    """An NDR exactly as the TMS feed sends it: becomes a case and gets its opener."""
    try:
        submitted = await evaluator.submit(ndr)
    except NdrNotAcceptedError:
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ndr_not_accepted",
            "This NDR cannot become a case: the customer's phone must be a 10-digit Indian number",
        ) from None
    except NdrNotAvailableError:
        raise _not_available() from None
    if not submitted.created:
        response.status_code = status.HTTP_200_OK
    return submitted.case


@router.get("/cases/{case_id}")
async def get_case(case_id: uuid.UUID, evaluator: EvaluatorServiceDep) -> EvalCaseOut:
    with _evaluator_errors():
        return await evaluator.case(case_id)


@router.post("/cases/{case_id}/messages")
async def send_message(
    case_id: uuid.UUID, message: EvalMessageIn, evaluator: EvaluatorServiceDep
) -> EvalCaseOut:
    """The customer's next message, answered before the response (allow ~30 s)."""
    with _evaluator_errors():
        return await evaluator.send(case_id, message.text)


@router.get("/metrics")
async def metrics(service: OpsMetricsServiceDep) -> OpsMetrics:
    """The ops head's numbers, over every case in this database."""
    return await service.snapshot()


@contextmanager
def _evaluator_errors() -> Iterator[None]:
    try:
        yield
    except EvalCaseNotFoundError:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "case_not_found", "No case has this id"
        ) from None
    except NoConversationError:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT,
            "no_conversation",
            "This customer was never contacted: they are on the opt-out list",
        ) from None
    except NdrNotAvailableError:
        raise _not_available() from None
    except ChatRateLimitedError as limited:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many messages: wait a moment",
            headers={"Retry-After": str(limited.retry_after)},
        ) from None


def _not_available() -> CodedHTTPException:
    return CodedHTTPException(
        status.HTTP_409_CONFLICT,
        "ndr_not_available",
        "This shipment has a case from the TMS feed: the evaluator uses test shipments only",
    )
