"""The customer chat (Phase 8). HTTP only: logic is in CustomerChatService.

Public, but every route needs the conversation's signed link in the X-Chat-Token
header (tests/test_route_guards.py checks it). A header, not the path: the access
log records paths, and the link must not end up in a log.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Response, status

from app.api.deps import ConversationServiceDep, CustomerChatServiceDep
from app.schemas.chat import ChatConversationOut, ChatMessageIn
from app.services.customer_chat import (
    ChatLinkExpiredError,
    ChatLinkNotFoundError,
    ChatRateLimitedError,
    OpenChat,
    answer_in_background,
)

CHAT_LINK_HEADER = "X-Chat-Token"

router = APIRouter(prefix="/chat", tags=["customer chat"])


async def open_chat(
    chat: CustomerChatServiceDep,
    token: Annotated[
        str | None, Header(alias=CHAT_LINK_HEADER, description="The chat link's token")
    ] = None,
) -> OpenChat:
    # A dependency, so FastAPI checks the link before it reads the body.
    try:
        return await chat.open(token)
    except ChatLinkNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found") from None
    except ChatLinkExpiredError:
        raise HTTPException(status.HTTP_410_GONE, "This chat link has expired") from None


OpenChatDep = Annotated[OpenChat, Depends(open_chat)]


@router.get("/conversation")
async def conversation(open_: OpenChatDep, chat: CustomerChatServiceDep) -> ChatConversationOut:
    return await chat.view(open_)


@router.post("/messages", status_code=status.HTTP_202_ACCEPTED)
async def send_message(
    body: ChatMessageIn,
    open_: OpenChatDep,
    chat: CustomerChatServiceDep,
    conversations: ConversationServiceDep,
    background: BackgroundTasks,
) -> Response:
    """Stored now, answered after the response: the chat polls for the reply."""
    try:
        await chat.send(open_, body.text)
    except ChatRateLimitedError as limited:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many messages: wait a moment",
            headers={"Retry-After": str(limited.retry_after)},
        ) from None
    if conversations is not None:
        background.add_task(answer_in_background, conversations, open_.conversation_id)
    return Response(status_code=status.HTTP_202_ACCEPTED)
