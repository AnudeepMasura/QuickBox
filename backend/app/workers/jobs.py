"""What the background worker runs, and how often."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.integrations.llm import LlmClient
from app.integrations.tms.client import TmsClient
from app.services.conversation_factory import build_conversation_service
from app.services.eval_tenants import TenantClients
from app.services.ndr_feed import NdrFeedPoller
from app.services.ndr_ingestion import NdrIngestionService
from app.services.no_reply import NoReplyService
from app.services.outreach import OutreachService
from app.services.retention import RetentionService
from app.workers.runner import PeriodicJob

SECONDS_PER_MINUTE = 60
# Outreach only touches the database, so it can run often: a new NDR waits at
# most one poll plus this before its opener (R-01 allows 30 minutes).
OUTREACH_INTERVAL_SECONDS = 15.0
# The no-reply timings are in minutes; a minute's lateness does not matter.
NO_REPLY_INTERVAL_SECONDS = 60.0
# Picks up what a crash left behind: a write at `submitting`, or a message
# nobody handled. Such a message waits at most STALE_MESSAGE_AFTER plus this.
CONVERSATION_RECOVERY_INTERVAL_SECONDS = 60.0
# Retention counts in days; an hourly run keeps each batch small.
RETENTION_INTERVAL_SECONDS = 3600.0


def build_jobs(
    settings: Settings,
    *,
    sessions: async_sessionmaker[AsyncSession],
    lock_engine: AsyncEngine,
    tms: TmsClient,
    llm: LlmClient | None,
    tenants: TenantClients | None = None,
) -> list[PeriodicJob]:
    """`llm` None: the agent decides on its rules alone (no GEMINI_API_KEY).

    `tenants`: evaluator tenants' clients, for recovering their cases' writes (Phase 15).
    """
    feed = NdrFeedPoller(
        tms,
        NdrIngestionService(sessions, pii_hash_key=settings.pii_hash_key),
        full_scan_every_seconds=settings.ndr_full_scan_interval_minutes * SECONDS_PER_MINUTE,
    )
    no_reply = NoReplyService(
        sessions,
        remind_after=timedelta(minutes=settings.no_reply_reminder_after_minutes),
        hand_off_after=timedelta(minutes=settings.no_reply_hand_off_after_minutes),
    )
    conversations = build_conversation_service(
        settings, sessions=sessions, lock_engine=lock_engine, tms=tms, llm=llm, tenants=tenants
    )
    retention = RetentionService(
        sessions, retain_for=timedelta(days=settings.personal_data_retention_days)
    )
    return [
        PeriodicJob("ndr-feed", settings.ndr_poll_interval_seconds, feed.tick),
        PeriodicJob(
            "outreach", OUTREACH_INTERVAL_SECONDS, OutreachService(sessions).open_conversations
        ),
        PeriodicJob("no-reply", NO_REPLY_INTERVAL_SECONDS, no_reply.sweep),
        PeriodicJob(
            "conversation-recovery", CONVERSATION_RECOVERY_INTERVAL_SECONDS, conversations.recover
        ),
        PeriodicJob("retention", RETENTION_INTERVAL_SECONDS, retention.purge),
    ]
