"""Replay the pilot's gold conversations through the real pipeline and score them.

    uv run python -m evals.replay ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
    uv run python -m evals.replay <jsonl> --llm oracle --limit 20 --json evals/results/run.json
    uv run python -m evals.replay --heldout       # our own wording (evals/heldout.py)
    uv run python -m evals.replay --heldout-v2    # the second set, measured on its own

Every run gets a throwaway schema (rf_eval_*, dropped at the end) and the real
services: the outreach opener, ConversationService (rules, redaction, LLM, policy,
TmsWriteService with its guards, outbox and idempotency keys) and NoReplyService.
The TMS is an in-process double (evals/tms_double.py) behind the real TmsClient,
so no request leaves this machine and no pack data reaches the live sandbox.

LLM modes:
    none    rules only: what runs today without GEMINI_API_KEY
    oracle  answers from the gold label: an upper bound for the workflow, not a
            score of understanding
    gemini  the configured model: needs GEMINI_API_KEY, is billed, and sends the
            redacted customer messages to Google
    groq    the configured Groq model: billed, sends redacted messages to Groq

Prints counts and failing conversation ids only, never a message or a gold value:
the pack is customer-shaped data and terminals get pasted around.
"""

import argparse
import asyncio
import datetime as dt
import json
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

import httpx2
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.core.config import Settings
from app.integrations.llm import LlmClient, LlmUsage
from app.integrations.llm.factory import build_llm_client
from app.integrations.tms.reattempt_window import IST
from app.models import Conversation, Message, NdrCase
from app.models.enums import Language
from app.repositories.cases import CaseRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.cases import NewCase
from app.security.pii import hash_phone
from app.services.conversation import ConversationService
from app.services.no_reply import NoReplyService
from app.services.ops_metrics import LlmPrices
from app.services.outreach import OutreachService
from app.services.tms_writes import TmsWriteService
from evals.db import eval_schema
from evals.gold import GoldAction, GoldConversation, load_gold
from evals.heldout import HELDOUT
from evals.heldout_v2 import HELDOUT_V2
from evals.oracle import OracleLlm
from evals.recording import RecordingLlm
from evals.scoring import Line, Observed, Report, score, summarize
from evals.tms_double import TmsDouble

# A Wednesday morning: today to +3 days (the re-attempt window) is never a Sunday,
# so a gold re-attempt is never refused for a reason the label could not know.
REFERENCE_NOW = dt.datetime(2026, 12, 23, 10, 0, tzinfo=IST)

# Every NDR event in the pilot pack is COD (2000 of 2000), so every eval case is too.
EVAL_PAYMENT_MODE = "COD"
EVAL_COD_AMOUNT_INR = 899
EVAL_CUSTOMER_NAME = "Eval Customer"
EVAL_COURIER_REMARK = "Evaluation replay"
# Hashes synthetic numbers only; an eval case never carries a real phone.
_EVAL_HASH_KEY = SecretStr("evaluation-replay-only-not-the-app-pii-key")
_EVAL_PHONE_PREFIX = "97"

# NDR data never says hinglish (app/models/enums.py): such a customer has no preference.
_CASE_LANGUAGE = {Language.EN: Language.EN, Language.HI: Language.HI, Language.TA: Language.TA}

# Large enough that one sweep reaches every open conversation of a run.
_SWEEP_BATCH = 10_000
_SWEEP_MARGIN = dt.timedelta(minutes=1)


class LlmMode(StrEnum):
    NONE = "none"
    ORACLE = "oracle"
    GEMINI = "gemini"
    GROQ = "groq"


_MODE_LABEL = {
    LlmMode.NONE: "rules only, no LLM",
    LlmMode.ORACLE: "oracle: answers come from the gold labels, an upper bound, not a model",
    LlmMode.GEMINI: "the configured Gemini model",
    LlmMode.GROQ: "the configured Groq model",
}


@dataclass(frozen=True)
class Replayed:
    conversation: GoldConversation
    checks: dict[str, bool]
    writes: int
    llm_calls: int
    usage: LlmUsage
    llm_failures: int


@dataclass
class _Pipeline:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    tms: TmsDouble
    conversations: ConversationService
    oracle: OracleLlm | None
    recorder: RecordingLlm | None


async def replay_all(
    conversations: list[GoldConversation], *, settings: Settings, mode: LlmMode
) -> list[Replayed]:
    """Each conversation on its own case, in a fresh schema; results in input order."""
    # Silent conversations first: their no-reply sweeps then find no one else waiting.
    order = sorted(
        range(len(conversations)),
        key=lambda i: conversations[i].gold.action is not GoldAction.NO_REPLY,
    )
    results: dict[int, Replayed] = {}
    async with eval_schema(settings) as engine, _pipeline(settings, engine, mode) as pipeline:
        for index in order:
            results[index] = await _replay_one(pipeline, index, conversations[index])
    return [results[index] for index in range(len(conversations))]


@asynccontextmanager
async def _pipeline(
    settings: Settings, engine: AsyncEngine, mode: LlmMode
) -> AsyncIterator[_Pipeline]:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tms = TmsDouble()
    async with httpx2.AsyncClient() as llm_http, aclosing(tms.client()) as client:
        oracle = OracleLlm() if mode is LlmMode.ORACLE else None
        inner: LlmClient | None = oracle
        if mode in (LlmMode.GEMINI, LlmMode.GROQ):
            if settings.llm_provider != mode.value:
                raise SystemExit(f"--llm {mode.value} requires LLM_PROVIDER={mode.value}")
            inner = build_llm_client(settings, http=llm_http)
            if inner is None:
                raise SystemExit(f"--llm {mode.value} needs the selected provider's key and model")
        recorder = RecordingLlm(inner) if inner is not None else None
        clock = _fixed(REFERENCE_NOW)
        yield _Pipeline(
            settings=settings,
            sessions=sessions,
            tms=tms,
            conversations=ConversationService(
                sessions,
                agent=UnderstandingAgent(recorder),
                tms=client,
                # The same clock as the policy: both must agree on what "tomorrow" is.
                writes=TmsWriteService(sessions, client, lock_engine=engine, clock=clock),
                lock_engine=engine,
                ops_contact=settings.ops_contact,
                llm_call_limit=settings.llm_max_calls_per_conversation,
                clock=clock,
            ),
            oracle=oracle,
            recorder=recorder,
        )


async def _replay_one(pipeline: _Pipeline, index: int, conversation: GoldConversation) -> Replayed:
    awb = f"EVAL{index:08d}"
    phone_hash = hash_phone(f"{_EVAL_PHONE_PREFIX}{index:08d}", _EVAL_HASH_KEY)
    pipeline.tms.add_shipment(
        awb,
        city=conversation.city,
        payment_mode=EVAL_PAYMENT_MODE,
        cod_amount=EVAL_COD_AMOUNT_INR,
        brand=conversation.brand,
    )
    async with pipeline.sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(
            NewCase(
                tms_ndr_id=f"NDREVAL{index:06d}",
                awb=awb,
                brand=conversation.brand,
                reason_code=conversation.reason_code,
                courier_remark=EVAL_COURIER_REMARK,
                attempt_no=1,
                attempted_at=REFERENCE_NOW - dt.timedelta(hours=1),
                payment_mode=EVAL_PAYMENT_MODE,
                cod_amount_inr=EVAL_COD_AMOUNT_INR,
                city=conversation.city,
                preferred_language=_CASE_LANGUAGE.get(conversation.language),
                customer_name=EVAL_CUSTOMER_NAME,
                customer_phone_hash=phone_hash,
            )
        )
        case_id = case.id
    await OutreachService(pipeline.sessions).open_conversations()
    async with pipeline.sessions() as session:
        conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.case_id == case_id)
        )
    if conversation_id is None:
        raise RuntimeError(f"no opener was sent for {conversation.conversation_id}")

    recorder = pipeline.recorder
    prompts_before = len(recorder.prompts) if recorder else 0
    usages_before = len(recorder.usages) if recorder else 0
    failures_before = recorder.failures if recorder else 0
    for turn, body in enumerate(conversation.customer_turns):
        if pipeline.oracle is not None:
            pipeline.oracle.expect(conversation, turn=turn)
        await pipeline.conversations.receive(conversation_id, body)
    if not conversation.customer_turns:
        await _let_time_pass(pipeline)
    prompts = tuple(recorder.prompts[prompts_before:]) if recorder else ()
    usage = _total(recorder.usages[usages_before:]) if recorder else LlmUsage()
    llm_failures = recorder.failures - failures_before if recorder else 0

    writes = tuple(write for write in pipeline.tms.writes if write.awb == awb)
    async with pipeline.sessions() as session:
        lines = (
            await session.execute(
                select(Message.sender, Message.body)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id)
            )
        ).all()
        case_row = await session.get(NdrCase, case_id)
        conversation_row = await session.get(Conversation, conversation_id)
        if case_row is None or conversation_row is None:
            raise RuntimeError(f"rows vanished for {conversation.conversation_id}")
        suppressed = await SuppressionRepository(session).is_suppressed(phone_hash)
    observed = Observed(
        writes=writes,
        transcript=tuple(Line(sender, body) for sender, body in lines),
        case_status=case_row.status,
        outcome=case_row.outcome,
        handler=conversation_row.handler,
        suppressed=suppressed,
        llm_prompts=prompts,
    )
    checks = score(
        conversation,
        observed,
        today=REFERENCE_NOW.date(),
        ops_contact=pipeline.settings.ops_contact,
    )
    return Replayed(
        conversation,
        checks,
        writes=len(writes),
        llm_calls=len(prompts),
        usage=usage,
        llm_failures=llm_failures,
    )


def _total(usages: list[LlmUsage]) -> LlmUsage:
    return LlmUsage(
        prompt_tokens=sum(u.prompt_tokens for u in usages),
        output_tokens=sum(u.output_tokens for u in usages),
        thinking_tokens=sum(u.thinking_tokens for u in usages),
        total_tokens=sum(u.total_tokens for u in usages),
    )


async def _let_time_pass(pipeline: _Pipeline) -> None:
    """The customer stays silent: first the reminder is due, then the hand-off.

    NoReplyService compares its clock with the database's message times (the
    server's now()), so these clocks run from real time, not REFERENCE_NOW.
    """
    settings = pipeline.settings
    remind_after = dt.timedelta(minutes=settings.no_reply_reminder_after_minutes)
    hand_off_after = dt.timedelta(minutes=settings.no_reply_hand_off_after_minutes)
    for ahead in (remind_after + _SWEEP_MARGIN, remind_after + hand_off_after + 2 * _SWEEP_MARGIN):
        sweeper = NoReplyService(
            pipeline.sessions,
            remind_after=remind_after,
            hand_off_after=hand_off_after,
            clock=_from_real_time(ahead),
            batch_size=_SWEEP_BATCH,
        )
        await sweeper.sweep()


def _fixed(moment: dt.datetime) -> Callable[[], dt.datetime]:
    return lambda: moment


def _from_real_time(ahead: dt.timedelta) -> Callable[[], dt.datetime]:
    return lambda: dt.datetime.now(dt.UTC) + ahead


def render(
    report: Report,
    *,
    mode: LlmMode,
    llm_calls: int,
    usage: LlmUsage | None = None,
    llm_failures: int = 0,
    prices: LlmPrices | None = None,
) -> str:
    lines = [
        f"RescueFlow replay: {report.total} conversations, LLM: {_MODE_LABEL[mode]}",
        f"passed every check  {_ratio(report.passed, report.total)}",
        "",
        "writes",
        f"  right (gold action + parameters)  {report.right_writes}",
        f"  precision  {_ratio(report.right_writes, report.writes_made)} of writes made",
        f"  recall     {_ratio(report.right_writes, report.writes_wanted)} of writes wanted",
        f"LLM calls  {llm_calls}",
    ]
    if usage is not None:
        lines += [
            f"LLM calls failed  {llm_failures}",
            f"LLM tokens  prompt {usage.prompt_tokens}, output {usage.output_tokens}, "
            f"thinking {usage.thinking_tokens}",
            f"LLM cost  {_cost_text(usage, prices)}",
        ]
    for title, counts in (
        ("checks", report.by_check),
        ("by gold action", report.by_action),
        ("by language", report.by_language),
        ("by reason code", report.by_reason),
    ):
        lines += ["", title]
        lines += [f"  {name:<24}{_ratio(*counts)}" for name, counts in sorted(counts.items())]
    lines += ["", f"failing conversations ({len(report.failures)})"]
    lines += [f"  {cid}: {', '.join(failed)}" for cid, failed in report.failures]
    return "\n".join(lines)


def _cost_text(usage: LlmUsage, prices: LlmPrices | None) -> str:
    if prices is None:
        return "not computed: no prices set (LLM_INR_PER_MILLION_INPUT/OUTPUT_TOKENS)"
    # Thinking tokens are billed as output (LlmUsage).
    cost = prices.cost(usage.prompt_tokens, usage.output_tokens + usage.thinking_tokens)
    return f"INR {cost:.4f}"


def _ratio(hits: int, total: int) -> str:
    if total == 0:
        return f"{hits}/0  n/a"
    return f"{hits}/{total}  {hits / total:.1%}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("conversations", type=Path, nargs="?", help="sample_conversations.jsonl")
    parser.add_argument(
        "--heldout", action="store_true", help="our held-out set (evals/heldout.py) instead"
    )
    parser.add_argument(
        "--heldout-v2",
        action="store_true",
        help="our second held-out set (evals/heldout_v2.py), measured on its own",
    )
    parser.add_argument("--llm", choices=[m.value for m in LlmMode], default=LlmMode.NONE.value)
    parser.add_argument("--limit", type=int, help="only the first N conversations")
    parser.add_argument("--json", type=Path, help="also write the counts here (git-ignored dir)")
    args = parser.parse_args(argv)
    sources = [args.conversations is not None, args.heldout, args.heldout_v2]
    if sum(sources) != 1:
        parser.error("give exactly one of: a JSONL file, --heldout, --heldout-v2")
    return args


def select_conversations(args: argparse.Namespace) -> list[GoldConversation]:
    if args.heldout:
        found = list(HELDOUT)
    elif args.heldout_v2:
        found = list(HELDOUT_V2)
    else:
        found = load_gold(args.conversations)
    return found[: args.limit]


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    mode = LlmMode(args.llm)
    conversations = select_conversations(args)
    settings = Settings()
    results = asyncio.run(replay_all(conversations, settings=settings, mode=mode))
    report = summarize(
        [(r.conversation, r.checks) for r in results], writes_made=[r.writes for r in results]
    )
    llm_calls = sum(r.llm_calls for r in results)
    usage = _total([r.usage for r in results])
    llm_failures = sum(r.llm_failures for r in results)
    print(
        render(
            report,
            mode=mode,
            llm_calls=llm_calls,
            usage=usage,
            llm_failures=llm_failures,
            prices=LlmPrices.from_settings(settings),
        )
    )
    if args.json:
        args.json.write_text(
            json.dumps(
                {
                    "mode": mode.value,
                    "llm_calls": llm_calls,
                    "llm_failures": llm_failures,
                    "usage": usage.model_dump(),
                    **asdict(report),
                },
                indent=2,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
