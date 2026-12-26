"""The evaluator API (Phase 15, docs/13-evaluator-api.md): the challenge's contract, exactly.

    POST /api/eval/conversations                {"awb", "tms_api_key"}
    POST /api/eval/conversations/{id}/messages  {"text"}

HTTP only: logic is in EvaluatorService. Mounted only when ENABLE_EVAL_ENDPOINTS is on
(main.py; refused in production). No token of our own: the evaluator's TMS sandbox key is
the credential, and a conversation id (random, ours) reaches only that evaluator's
conversation (`EVAL` in tests/test_route_guards.py). Paths carry conversation ids, never an
AWB or a key: the access log records paths.
"""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import EvaluatorServiceDep
from app.core.errors import CodedHTTPException
from app.integrations.tms.errors import TmsProtocolError, TmsTransientError
from app.schemas.evaluator import (
    EvalAgentMessage,
    EvalMessageIn,
    EvalRepliesOut,
    EvalStartIn,
    EvalStartOut,
)
from app.services.customer_chat import ChatRateLimitedError
from app.services.evaluator import (
    AnswerNotReadyError,
    ConversationBusyError,
    ConversationNotFoundError,
    CustomerOptedOutError,
    NdrNotAcceptedError,
    ShipmentNotFoundError,
    TenantKeyRejectedError,
)

# When the TMS stays down: about one rate-limit window.
TMS_RETRY_AFTER_SECONDS = 60

router = APIRouter(prefix="/eval", tags=["evaluator"])


@router.post("/conversations")
async def start_conversation(body: EvalStartIn, evaluator: EvaluatorServiceDep) -> EvalStartOut:
    """Read the shipment's NDR with the evaluator's key and send the opener."""
    try:
        started = await evaluator.start(body.awb, body.tms_api_key)
    except ChatRateLimitedError as limited:
        raise _rate_limited(limited) from None
    except TenantKeyRejectedError:
        raise CodedHTTPException(
            status.HTTP_401_UNAUTHORIZED, "tms_key_rejected", "The TMS refused this tms_api_key"
        ) from None
    except ShipmentNotFoundError:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "shipment_not_found", "The TMS has no NDR for this AWB"
        ) from None
    except NdrNotAcceptedError:
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ndr_not_accepted",
            "This NDR cannot become a case: the customer's phone must be a 10-digit Indian number",
        ) from None
    except CustomerOptedOutError:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT,
            "customer_opted_out",
            "This customer opted out: they are never messaged again",
        ) from None
    except TmsTransientError as error:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "tms_unavailable",
            "The TMS did not answer in time: try again shortly",
            headers={"Retry-After": str(round(error.retry_after or TMS_RETRY_AFTER_SECONDS))},
        ) from None
    except TmsProtocolError:
        raise CodedHTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "tms_bad_response",
            "The TMS answered in a shape we do not know",
        ) from None
    return EvalStartOut(
        conversation_id=started.conversation_id,
        messages=[EvalAgentMessage(text=text) for text in started.messages],
    )


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: str, body: EvalMessageIn, evaluator: EvaluatorServiceDep
) -> EvalRepliesOut:
    """The customer's next message; the agent's answers, after any TMS write it made."""
    try:
        answers = await evaluator.reply(conversation_id, body.text)
    except ConversationNotFoundError:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND,
            "conversation_not_found",
            "No evaluator conversation has this id",
        ) from None
    except ChatRateLimitedError as limited:
        raise _rate_limited(limited) from None
    except ConversationBusyError:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT,
            "conversation_busy",
            "Another message to this conversation is still being answered",
        ) from None
    except AnswerNotReadyError:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "answer_pending",
            "The message is stored and will be answered: the answer was not ready in time",
        ) from None
    return EvalRepliesOut(messages=[EvalAgentMessage(text=text) for text in answers])


def _rate_limited(limited: ChatRateLimitedError) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many requests: wait a moment",
        headers={"Retry-After": str(limited.retry_after)},
    )
