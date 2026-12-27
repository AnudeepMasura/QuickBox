"""The ops dashboard (Phase 9). HTTP only: logic is in DeskService and OpsMetricsService.

Every route needs a signed-in ops user (tests/test_route_guards.py); the numbers
and the brand policies (Phase 20) need the ops head. After a desk action,
ConversationService handles any customer message that arrived meanwhile: that
message's own handling found the conversation lock taken by the desk and left it
(docs/10-ops-dashboard.md).
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status

from app.api.auth import CurrentOpsUser, require_role
from app.api.deps import (
    BrandPolicyServiceDep,
    ConversationServiceDep,
    DeskServiceDep,
    OpsMetricsServiceDep,
)
from app.core.errors import CodedHTTPException
from app.models.case import BRAND_MAX_LENGTH, TMS_ID_MAX_LENGTH
from app.models.enums import CaseStatus, Language, OpsRole, ReasonCode
from app.schemas.brand_policies import BrandPolicyIn, BrandPolicyList, BrandPolicyOut
from app.schemas.ops import (
    MAX_CURSOR_LENGTH,
    BrandList,
    ConversationDetail,
    ConversationPage,
    ConversationView,
    DeskFilters,
    DeskMessageIn,
    InvalidCursorError,
    OpsMetrics,
    PageCursor,
)
from app.services.brand_policies import UnknownBrandError
from app.services.conversation import ConversationService
from app.services.customer_chat import answer_in_background
from app.services.desk import (
    DEFAULT_PAGE_SIZE,
    CaseClosedError,
    ConversationBusyError,
    ConversationNotFoundError,
    CustomerOptedOutError,
    NotYourConversationError,
)
from app.services.ops_auth import OpsIdentity

MAX_PAGE_SIZE = 100
# AWBs and cursors are plain tokens; anything else is a typo or a probe.
_PLAIN_ID_PATTERN = r"^[A-Za-z0-9_-]+$"

router = APIRouter(prefix="/ops", tags=["ops dashboard"])


@router.get("/conversations")
async def list_conversations(
    user: CurrentOpsUser,
    desk: DeskServiceDep,
    view: ConversationView = ConversationView.QUEUE,
    awb: Annotated[
        str | None, Query(min_length=1, max_length=TMS_ID_MAX_LENGTH, pattern=_PLAIN_ID_PATTERN)
    ] = None,
    cursor: Annotated[
        str | None, Query(max_length=MAX_CURSOR_LENGTH, pattern=_PLAIN_ID_PATTERN)
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    brand: Annotated[str | None, Query(min_length=1, max_length=BRAND_MAX_LENGTH)] = None,
    reason_code: ReasonCode | None = None,
    language: Language | None = None,
    case_status: CaseStatus | None = None,
) -> ConversationPage:
    start = None
    if cursor is not None:
        try:
            start = PageCursor.decode(cursor)
        except InvalidCursorError:
            raise CodedHTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_cursor",
                "This place in the list is not valid; start from the top",
            ) from None
    filters = DeskFilters(
        brand=brand, reason_code=reason_code, language=language, case_status=case_status
    )
    return await desk.page(
        view=view, user_id=user.id, awb=awb, filters=filters, cursor=start, limit=limit
    )


@router.get("/brands")
async def list_brands(_user: CurrentOpsUser, desk: DeskServiceDep) -> BrandList:
    return BrandList(brands=await desk.brands())


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: uuid.UUID, _user: CurrentOpsUser, desk: DeskServiceDep
) -> ConversationDetail:
    with _desk_errors():
        return await desk.detail(conversation_id)


@router.post("/conversations/{conversation_id}/takeover", status_code=status.HTTP_204_NO_CONTENT)
async def take_over(
    conversation_id: uuid.UUID,
    user: CurrentOpsUser,
    desk: DeskServiceDep,
    conversations: ConversationServiceDep,
    background: BackgroundTasks,
) -> Response:
    with _desk_errors():
        await desk.take_over(conversation_id, user)
    _handle_waiting_messages(background, conversations, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_204_NO_CONTENT)
async def reply(
    conversation_id: uuid.UUID,
    message: DeskMessageIn,
    user: CurrentOpsUser,
    desk: DeskServiceDep,
    conversations: ConversationServiceDep,
    background: BackgroundTasks,
) -> Response:
    with _desk_errors():
        await desk.reply(conversation_id, user, message.text)
    _handle_waiting_messages(background, conversations, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/conversations/{conversation_id}/close", status_code=status.HTTP_204_NO_CONTENT)
async def close(
    conversation_id: uuid.UUID,
    user: CurrentOpsUser,
    desk: DeskServiceDep,
    conversations: ConversationServiceDep,
    background: BackgroundTasks,
) -> Response:
    with _desk_errors():
        await desk.close(conversation_id, user)
    _handle_waiting_messages(background, conversations, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/metrics", dependencies=[Depends(require_role(OpsRole.OPS_HEAD))])
async def metrics(service: OpsMetricsServiceDep) -> OpsMetrics:
    return await service.snapshot()


OpsHead = Annotated[OpsIdentity, Depends(require_role(OpsRole.OPS_HEAD))]


@router.get("/brand-policies", dependencies=[Depends(require_role(OpsRole.OPS_HEAD))])
async def list_brand_policies(service: BrandPolicyServiceDep) -> BrandPolicyList:
    return BrandPolicyList(brands=await service.listing())


@router.put("/brand-policies")
async def set_brand_policy(
    change: BrandPolicyIn, user: OpsHead, service: BrandPolicyServiceDep
) -> BrandPolicyOut:
    try:
        return await service.save(change, author_id=user.id)
    except UnknownBrandError:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "unknown_brand", "No case has this brand."
        ) from None


def _handle_waiting_messages(
    background: BackgroundTasks,
    conversations: ConversationService | None,
    conversation_id: uuid.UUID,
) -> None:
    # Without a TMS key in this process, the worker's recover() handles them instead.
    if conversations is not None:
        background.add_task(answer_in_background, conversations, conversation_id)


def _conflict(code: str, message: str) -> CodedHTTPException:
    return CodedHTTPException(status.HTTP_409_CONFLICT, code, message)


@contextmanager
def _desk_errors() -> Iterator[None]:
    try:
        yield
    except ConversationNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found") from None
    except ConversationBusyError:
        raise _conflict(
            "conversation_busy",
            "The bot is working on this conversation. Try again in a moment.",
        ) from None
    except CaseClosedError:
        raise _conflict("case_closed", "This case is closed.") from None
    except NotYourConversationError:
        raise _conflict("not_your_conversation", "Take over this conversation first.") from None
    except CustomerOptedOutError:
        raise _conflict(
            "customer_opted_out", "This customer opted out. They cannot be messaged."
        ) from None
