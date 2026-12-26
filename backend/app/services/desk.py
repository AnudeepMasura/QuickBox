"""The ops desk (R-30, R-31, R-34): every conversation, take one over, reply, close it.

Every desk action holds the conversation's advisory lock (LockNamespace.CONVERSATION),
the lock ConversationService holds while it handles a message and sends a TMS write.
So a takeover never lands between the bot's last check and its write (docs/07). The
lock is a try-lock: while the bot is working, the desk is told to try again a moment
later (ConversationBusyError), instead of waiting on a slow TMS call.

Desk messages are stored only here, after the opt-out list (K5); tests/test_desk_send_path.py
fails on any other path. The customer sees them as "Dellivery support", never a name.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, assert_never

from sqlalchemy import ColumnElement, Select, and_, func, literal, or_, select, true, tuple_
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.locks import LockNamespace, advisory_lock
from app.models import Conversation, Message, NdrCase, OpsUser
from app.models.enums import (
    CaseEventKind,
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    MessageSender,
)
from app.nlu.opt_out import is_opt_out
from app.repositories.case_events import CaseEventRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.ops import (
    ConversationDetail,
    ConversationPage,
    ConversationSummary,
    ConversationView,
    DeskFilters,
    DeskMessageOut,
    PageCursor,
    ViewCounts,
)
from app.security.chat_links import ChatLinkSigner, chat_link_url
from app.services.ops_auth import OpsIdentity

DEFAULT_PAGE_SIZE = 50
# Brands offered as a filter: a handful in the pilot; the cap bounds a bad feed.
MAX_BRANDS = 200
_NO_FILTERS = DeskFilters()
# The latest messages of one conversation; a delivery chat rarely has more.
DEFAULT_MESSAGE_LIMIT = 200
# A long case has a few dozen events; the cap keeps a runaway one from flooding the page.
TIMELINE_LIMIT = 200
# Notes on desk actions (sender "system", with the person as author): desk only.
NOTE_TAKEN_OVER = "Took over the conversation."
NOTE_TAKEN_FROM = "Took over from {previous}."
NOTE_CLOSED = "Closed the case."
NOTE_PICKED_UP = "Picked up the case after the bot ended it politely."

_DeskUser = aliased(OpsUser)


class ConversationNotFoundError(Exception):
    pass


class ConversationBusyError(Exception):
    """The bot (or another desk action) holds the conversation right now."""


class CaseClosedError(Exception):
    pass


class NotYourConversationError(Exception):
    """Only the person holding a conversation may reply or close it."""


class CustomerOptedOutError(Exception):
    """On the opt-out list: never messaged again, by the bot or a person (R-20)."""


class DeskService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        lock_engine: AsyncEngine,
        links: ChatLinkSigner,
        frontend_url: str,
        link_ttl: timedelta,
        message_limit: int = DEFAULT_MESSAGE_LIMIT,
    ) -> None:
        self._sessions = sessions
        self._lock_engine = lock_engine
        self._links = links
        self._frontend_url = frontend_url
        self._link_ttl = link_ttl
        self._message_limit = message_limit

    # ---------- reading ----------

    async def page(
        self,
        *,
        view: ConversationView,
        user_id: uuid.UUID,
        awb: str | None = None,
        filters: DeskFilters = _NO_FILTERS,
        cursor: PageCursor | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> ConversationPage:
        """Latest activity first. `awb` narrows it to one shipment's conversations;
        `filters` narrow the list and its tab counts alike."""
        query = _listing().where(_in_view(view, user_id), *_matching(filters))
        if awb is not None:
            query = query.where(NdrCase.awb == awb)
        if cursor is not None:
            query = query.where(
                tuple_(Conversation.last_message_at, Conversation.id)
                < tuple_(literal(cursor.last_message_at), literal(cursor.conversation_id))
            )
        # One more than asked: tells whether a next page exists without counting.
        query = query.order_by(Conversation.last_message_at.desc(), Conversation.id.desc())
        async with self._sessions() as session:
            rows = (await session.execute(query.limit(limit + 1))).all()
            counts = await _counts(session, user_id, filters)
        items = [ConversationSummary(**_summary(*row)) for row in rows[:limit]]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = PageCursor(
                last_message_at=last.last_message_at, conversation_id=last.conversation_id
            ).encode()
        return ConversationPage(items=items, next_cursor=next_cursor, counts=counts)

    async def brands(self) -> list[str]:
        """Every brand with a conversation, for the brand filter."""
        query = (
            select(NdrCase.brand)
            .join(Conversation, Conversation.case_id == NdrCase.id)
            .distinct()
            .order_by(NdrCase.brand)
            .limit(MAX_BRANDS)
        )
        async with self._sessions() as session:
            return list((await session.scalars(query)).all())

    async def detail(self, conversation_id: uuid.UUID) -> ConversationDetail:
        async with self._sessions() as session:
            row = (
                await session.execute(_listing().where(Conversation.id == conversation_id))
            ).one_or_none()
            if row is None:
                raise ConversationNotFoundError
            conversation, case, desk_user = row
            opted_out = await SuppressionRepository(session).is_suppressed(case.customer_phone_hash)
            messages = await self._messages(session, conversation_id)
            timeline = await CaseEventRepository(session).for_case(case.id, limit=TIMELINE_LIMIT)
        token = self._links.token_for(conversation_id)
        return ConversationDetail(
            **_summary(conversation, case, desk_user),
            courier_remark=case.courier_remark,
            attempted_at=case.attempted_at,
            payment_mode=case.payment_mode,
            cod_amount_inr=case.cod_amount_inr,
            stage=conversation.stage,
            customer_opted_out=opted_out,
            llm_calls=conversation.llm_calls,
            chat_url=chat_link_url(self._frontend_url, token),
            chat_link_expires_at=conversation.created_at + self._link_ttl,
            messages=messages,
            timeline=timeline,
        )

    async def _messages(
        self, session: AsyncSession, conversation_id: uuid.UUID
    ) -> list[DeskMessageOut]:
        author = aliased(OpsUser)
        query = (
            select(Message, author.username)
            .outerjoin(author, author.id == Message.author_id)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(self._message_limit)
        )
        newest_first = (await session.execute(query)).all()
        return [
            DeskMessageOut(
                id=message.id,
                sender=message.sender,
                body=message.body,
                sent_at=message.created_at,
                author=username,
            )
            for message, username in reversed(newest_first)
        ]

    # ---------- acting ----------

    async def take_over(self, conversation_id: uuid.UUID, user: OpsIdentity) -> None:
        """The bot stops; `user` holds the conversation (from the queue or a colleague).

        A case the bot ended politely (abuse) stays closed: picking it up only records
        who looked at it, which takes it off the queue (R-34)."""
        async with self._holding(conversation_id), self._sessions.begin() as session:
            conversation, case = await _locked(session, conversation_id)
            if case.status is CaseStatus.CLOSED:
                if not _waits_for_a_look(conversation, case):
                    raise CaseClosedError
                conversation.handler = ConversationHandler.DESK
                conversation.desk_user_id = user.id
                await ConversationRepository(session).add_message(
                    conversation.id,
                    sender=MessageSender.SYSTEM,
                    body=NOTE_PICKED_UP,
                    author_id=user.id,
                )
                await CaseEventRepository(session).add(
                    case.id, CaseEventKind.TAKEN_OVER, actor_id=user.id
                )
                return
            if conversation.desk_user_id == user.id:
                return
            note = NOTE_TAKEN_OVER
            if conversation.desk_user_id is not None:
                previous = await session.scalar(
                    select(OpsUser.username).where(OpsUser.id == conversation.desk_user_id)
                )
                note = NOTE_TAKEN_FROM.format(previous=previous)
            conversation.handler = ConversationHandler.DESK
            conversation.desk_user_id = user.id
            case.status = CaseStatus.HANDED_OFF
            await ConversationRepository(session).add_message(
                conversation.id, sender=MessageSender.SYSTEM, body=note, author_id=user.id
            )
            await CaseEventRepository(session).add(
                case.id, CaseEventKind.TAKEN_OVER, actor_id=user.id
            )

    async def reply(self, conversation_id: uuid.UUID, user: OpsIdentity, text: str) -> None:
        async with self._holding(conversation_id), self._sessions.begin() as session:
            conversation, case = await _locked(session, conversation_id)
            _check_holder(conversation, case, user)
            if await SuppressionRepository(session).is_suppressed(case.customer_phone_hash):
                raise CustomerOptedOutError
            messages = ConversationRepository(session)
            # A STOP stored while the desk held the lock is not on the list yet: the bot
            # handles it once the lock is free. The rule the bot applies at the desk.
            if any(
                is_opt_out(body)
                for body in await messages.unhandled_customer_texts(conversation.id)
            ):
                raise CustomerOptedOutError
            await messages.add_message(
                conversation.id, sender=MessageSender.DESK, body=text, author_id=user.id
            )

    async def close(self, conversation_id: uuid.UUID, user: OpsIdentity) -> None:
        """The desk finished it by hand. A write the bot left half-done is dropped by
        ConversationService.recover(): the case is no longer the bot's."""
        async with self._holding(conversation_id), self._sessions.begin() as session:
            conversation, case = await _locked(session, conversation_id)
            _check_holder(conversation, case, user)
            await CaseRepository(session).close(
                case.id, CaseOutcome.CLOSED_BY_DESK, actor_id=user.id
            )
            await ConversationRepository(session).add_message(
                conversation.id, sender=MessageSender.SYSTEM, body=NOTE_CLOSED, author_id=user.id
            )

    @asynccontextmanager
    async def _holding(self, conversation_id: uuid.UUID) -> AsyncIterator[None]:
        async with advisory_lock(
            self._lock_engine, LockNamespace.CONVERSATION, str(conversation_id)
        ) as held:
            if not held:
                raise ConversationBusyError
            yield


def _listing() -> Select[tuple[Conversation, NdrCase, str | None]]:
    return (
        select(Conversation, NdrCase, _DeskUser.username)
        .join(NdrCase, NdrCase.id == Conversation.case_id)
        .outerjoin(_DeskUser, _DeskUser.id == Conversation.desk_user_id)
    )


def _waits_for_a_look(conversation: Conversation, case: NdrCase) -> bool:
    """Closed by the bot after abuse, and nobody on the desk has picked it up yet."""
    return case.outcome is CaseOutcome.ENDED_POLITELY and conversation.desk_user_id is None


def _in_view(view: ConversationView, user_id: uuid.UUID) -> ColumnElement[bool]:
    is_open = NdrCase.status != CaseStatus.CLOSED
    match view:
        case ConversationView.QUEUE:
            # Hand-offs nobody holds, and abuse cases nobody has looked at (R-34). The
            # second rule is _waits_for_a_look() in SQL.
            return and_(
                Conversation.desk_user_id.is_(None),
                or_(
                    and_(is_open, Conversation.handler == ConversationHandler.DESK),
                    NdrCase.outcome == CaseOutcome.ENDED_POLITELY,
                ),
            )
        case ConversationView.MINE:
            return and_(is_open, Conversation.desk_user_id == user_id)
        case ConversationView.BOT:
            return and_(
                NdrCase.status == CaseStatus.IN_PROGRESS,
                Conversation.handler == ConversationHandler.BOT,
            )
        case ConversationView.CLOSED:
            return NdrCase.status == CaseStatus.CLOSED
        case ConversationView.ALL:
            return true()
        case _:
            assert_never(view)


def _matching(filters: DeskFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.brand is not None:
        conditions.append(NdrCase.brand == filters.brand)
    if filters.reason_code is not None:
        conditions.append(NdrCase.reason_code == filters.reason_code)
    if filters.language is not None:
        conditions.append(Conversation.language == filters.language)
    if filters.case_status is not None:
        conditions.append(NdrCase.status == filters.case_status)
    return conditions


async def _counts(session: AsyncSession, user_id: uuid.UUID, filters: DeskFilters) -> ViewCounts:
    query = (
        select(
            *(
                func.count().filter(_in_view(view, user_id)).label(view.value)
                for view in ConversationView
            )
        )
        .join_from(Conversation, NdrCase, NdrCase.id == Conversation.case_id)
        .where(*_matching(filters))
    )
    return ViewCounts.model_validate(dict((await session.execute(query)).one()._mapping))


async def _locked(
    session: AsyncSession, conversation_id: uuid.UUID
) -> tuple[Conversation, NdrCase]:
    row = (
        await session.execute(
            select(Conversation, NdrCase)
            .join(NdrCase, NdrCase.id == Conversation.case_id)
            .where(Conversation.id == conversation_id)
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        raise ConversationNotFoundError
    conversation, case = row
    return conversation, case


def _check_holder(conversation: Conversation, case: NdrCase, user: OpsIdentity) -> None:
    if case.status is CaseStatus.CLOSED:
        raise CaseClosedError
    if conversation.desk_user_id != user.id:
        raise NotYourConversationError


def _summary(conversation: Conversation, case: NdrCase, desk_user: str | None) -> dict[str, Any]:
    return {
        "conversation_id": conversation.id,
        "awb": case.awb,
        "brand": case.brand,
        "customer_name": case.customer_name,
        "city": case.city,
        "reason_code": case.reason_code,
        "attempt_no": case.attempt_no,
        "case_status": case.status,
        "outcome": case.outcome,
        "handler": conversation.handler,
        "desk_user": desk_user,
        "language": conversation.language,
        "last_message_at": conversation.last_message_at,
    }
