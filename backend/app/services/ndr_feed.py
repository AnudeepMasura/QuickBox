"""Finds NDRs by polling the TMS feed (R-03).

Polling is the source of truth: the webhook drops events (CALL:5), so this
alone must find every open NDR. Feed facts used here (docs/03-tms-api.md, OBS):
seed order; a closed NDR drops out and later ones shift left; new NDRs are
appended at the tail; a page past the end answers 200 with no items.

Strategy:
- **Full scan** at start and every `full_scan_every_seconds` (reconciliation),
  read tail → head. Closures only move NDRs onto earlier pages, which this order
  has not read yet, so none is skipped. The very first scan reads page 1 first
  to learn the total; later scans start from the total seen last.
- **Tail poll** in between: the last two pages, because new NDRs arrive at the
  tail and closures since the last poll can pull the tail back across a page.
- **Out of budget** (the shared rate limiter will not wait that long, or the TMS
  is failing): the tick stops, the scan keeps its place, the next tick goes on.
  Feed reads are LOW priority, so they never starve customer conversations.

State lives in memory: a restarted worker simply starts with a full scan.
"""

import logging
import math
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.integrations.tms.client import NDR_PAGE_SIZE, NdrStatus
from app.integrations.tms.errors import TmsTransientError
from app.integrations.tms.schemas import NdrPage, TmsNdr
from app.services.ndr_ingestion import IngestResult

logger = logging.getLogger(__name__)

TAIL_PAGES = 2
_OPEN: NdrStatus = "open"


class NdrFeed(Protocol):
    async def list_ndrs(
        self, *, status: NdrStatus, page: int, per_page: int = NDR_PAGE_SIZE
    ) -> NdrPage: ...


class NdrSink(Protocol):
    async def ingest(self, ndrs: Sequence[TmsNdr]) -> IngestResult: ...


class FeedTick(BaseModel):
    model_config = ConfigDict(frozen=True)

    pages_read: int = 0
    ingested: IngestResult = IngestResult()
    paused: bool = False  # stopped early (budget / TMS trouble); continues next tick


def last_page(total: int) -> int:
    return max(1, math.ceil(total / NDR_PAGE_SIZE))


def _tail_start(total: int) -> int:
    return max(1, last_page(total) - (TAIL_PAGES - 1))


class NdrFeedPoller:
    def __init__(
        self,
        feed: NdrFeed,
        ingestion: NdrSink,
        *,
        full_scan_every_seconds: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._feed = feed
        self._ingestion = ingestion
        self._full_scan_every = full_scan_every_seconds
        self._monotonic = monotonic
        self._total: int | None = None  # as of the last page read
        self._scan_pages: list[int] | None = None  # pages left in the running full scan
        self._last_scan_finished: float | None = None
        self._tick = FeedTick()

    @property
    def scanning(self) -> bool:
        return self._scan_pages is not None

    async def tick(self) -> FeedTick:
        """One unit of polling work. Raises only for non-transient failures."""
        self._tick = FeedTick()
        try:
            if self._scan_pages is None and self._scan_due():
                await self._start_scan()
            if self._scan_pages is not None:
                await self._continue_scan(self._scan_pages)
            elif self._total is not None:  # always, once a scan has finished
                await self._poll_tail(self._total)
        except TmsTransientError:
            # Normal under a shared 30/min budget: not an error, no traceback.
            self._tick = self._tick.model_copy(update={"paused": True})
        self._log(self._tick)
        return self._tick

    def _scan_due(self) -> bool:
        return (
            self._total is None
            or self._last_scan_finished is None
            or self._monotonic() - self._last_scan_finished >= self._full_scan_every
        )

    async def _start_scan(self) -> None:
        if self._total is not None:
            self._scan_pages = list(range(last_page(self._total), 0, -1))
            return
        first = await self._read(1)
        # Page 1 is read again at the end (NDRs may shift onto it meanwhile),
        # unless it already held the whole feed.
        self._scan_pages = (
            [] if first.next_page is None else list(range(last_page(first.total), 0, -1))
        )

    async def _continue_scan(self, pages: list[int]) -> None:
        while pages:
            await self._read(pages[0])
            pages.pop(0)  # only once the page is safely ingested
        self._finish_scan()

    def _finish_scan(self) -> None:
        self._scan_pages = None
        self._last_scan_finished = self._monotonic()

    async def _poll_tail(self, total: int) -> None:
        start = _tail_start(total)
        page = await self._read(start)
        if not page.data and start > last_page(page.total):
            # Closures pulled the tail back before our first page: read the real tail.
            page = await self._read(_tail_start(page.total))
        while page.next_page is not None:
            page = await self._read(page.next_page)

    async def _read(self, page_number: int) -> NdrPage:
        page = await self._feed.list_ndrs(status=_OPEN, page=page_number)
        ingested = await self._ingestion.ingest(page.data)
        self._total = page.total
        self._tick = self._tick.model_copy(
            update={
                "pages_read": self._tick.pages_read + 1,
                "ingested": self._tick.ingested + ingested + IngestResult(skipped=page.skipped),
            }
        )
        return page

    def _log(self, tick: FeedTick) -> None:
        # Prefixed: plain names like "created" are LogRecord attributes and raise.
        counts = {
            "ndr_pages": tick.pages_read,
            "ndr_created": tick.ingested.created,
            "ndr_skipped": tick.ingested.skipped,
            "ndr_paused": tick.paused,
            "ndr_scanning": self.scanning,
        }
        if tick.ingested.skipped:
            logger.warning("NDR feed: some NDRs could not become cases", extra=counts)
        elif tick.ingested.created or tick.paused:
            logger.info("NDR feed polled", extra=counts)
        else:
            logger.debug("NDR feed polled", extra=counts)
