"""NdrFeedPoller against an in-memory feed that pages like the real one (OBS).

Feed facts it relies on (docs/03-tms-api.md): seed order; closed NDRs drop out
and later ones shift left; new NDRs are appended at the tail; a page past the
end answers 200 with no items and `next_page: null`.
"""

from collections.abc import Callable, Sequence

import pytest

from app.integrations.tms.client import NDR_PAGE_SIZE, NdrStatus
from app.integrations.tms.errors import TmsProtocolError, TmsTransientError
from app.integrations.tms.schemas import NdrPage, TmsNdr
from app.services.ndr_feed import NdrFeedPoller
from app.services.ndr_ingestion import IngestResult
from tests import tms_payloads as fake

pytestmark = pytest.mark.anyio

FULL_SCAN_EVERY = 1800.0


def ndr_id(n: int) -> str:
    return f"NDRFEED{n:05d}"


class FakeFeed:
    def __init__(self, count: int) -> None:
        self.open = [ndr_id(n) for n in range(count)]
        self.pages_read: list[int] = []
        self.budget: int | None = None  # requests left before "rate limited"
        self.failure: Exception | None = None
        self.malformed_per_page = 0  # extra items the page model must drop
        self.after_read: Callable[[int], None] = lambda page: None
        self._next = count

    def append(self, how_many: int) -> list[str]:
        new = [ndr_id(self._next + i) for i in range(how_many)]
        self._next += how_many
        self.open.extend(new)
        return new

    def close(self, ids: Sequence[str]) -> None:
        self.open = [i for i in self.open if i not in set(ids)]

    async def list_ndrs(
        self, *, status: NdrStatus, page: int, per_page: int = NDR_PAGE_SIZE
    ) -> NdrPage:
        assert status == "open"
        if self.failure is not None:
            raise self.failure
        if self.budget is not None:
            if self.budget == 0:
                raise TmsTransientError("TMS rate limit reached", status_code=429, retry_after=30)
            self.budget -= 1
        self.pages_read.append(page)
        start = (page - 1) * per_page
        items = self.open[start : start + per_page]
        malformed = [fake.ndr(reason_code="SOMETHING_NEW")] * self.malformed_per_page
        body = fake.ndr_page(
            [fake.ndr(ndr_id=i, awb=i) for i in items] + malformed,
            page=page,
            total=len(self.open),
            next_page=page + 1 if start + per_page < len(self.open) else None,
        )
        self.after_read(page)
        return NdrPage.model_validate(body)


class RecordingIngestion:
    def __init__(self) -> None:
        self.seen: set[str] = set()

    async def ingest(self, ndrs: Sequence[TmsNdr]) -> IngestResult:
        new = {n.ndr_id for n in ndrs} - self.seen
        self.seen |= new
        return IngestResult(created=len(new), known=len(ndrs) - len(new))


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Harness:
    def __init__(self, count: int) -> None:
        self.feed = FakeFeed(count)
        self.ingestion = RecordingIngestion()
        self.clock = Clock()
        self.poller = NdrFeedPoller(
            self.feed, self.ingestion, full_scan_every_seconds=FULL_SCAN_EVERY, monotonic=self.clock
        )

    async def scan_fully(self) -> None:
        await self.poller.tick()
        assert not self.poller.scanning
        self.feed.pages_read.clear()


# ---------- the full scan ----------


async def test_the_first_tick_scans_everything_from_the_tail_back() -> None:
    h = Harness(120)  # 3 pages

    await h.poller.tick()

    # Page 1 first to learn the total, then tail → head (page 1 again, last).
    assert h.feed.pages_read == [1, 3, 2, 1]
    assert h.ingestion.seen == set(h.feed.open)
    assert not h.poller.scanning


async def test_ndrs_shifting_to_earlier_pages_mid_scan_are_not_missed() -> None:
    # Closures shift later NDRs left. Scanning tail → head, an NDR can only move
    # onto a page not read yet; a head → tail scan would skip it.
    h = Harness(100)
    originally_open = set(h.feed.open)

    def close_three_after_the_first_read(page: int) -> None:
        if len(h.feed.pages_read) == 1:
            h.feed.close(h.feed.open[:3])

    h.feed.after_read = close_three_after_the_first_read
    await h.poller.tick()

    assert h.ingestion.seen == originally_open


async def test_a_scan_out_of_budget_pauses_and_resumes_where_it_stopped() -> None:
    h = Harness(120)
    h.feed.budget = 2

    report = await h.poller.tick()

    assert (report.paused, h.poller.scanning, h.feed.pages_read) == (True, True, [1, 3])

    h.feed.budget = None
    await h.poller.tick()

    assert h.feed.pages_read == [1, 3, 2, 1]  # nothing read twice except the final page 1
    assert h.ingestion.seen == set(h.feed.open)


async def test_an_unexpected_error_propagates_and_the_scan_resumes_at_the_same_page() -> None:
    h = Harness(120)
    h.feed.budget = 2
    await h.poller.tick()
    h.feed.budget = None
    h.feed.failure = TmsProtocolError("unreadable page")

    with pytest.raises(TmsProtocolError):
        await h.poller.tick()

    h.feed.failure = None
    await h.poller.tick()
    assert h.feed.pages_read == [1, 3, 2, 1]


async def test_the_full_scan_repeats_once_its_interval_has_passed() -> None:
    h = Harness(120)
    await h.scan_fully()

    h.clock.now += FULL_SCAN_EVERY
    await h.poller.tick()

    # The total is known now, so the repeat starts straight at the tail.
    assert h.feed.pages_read == [3, 2, 1]


async def test_an_empty_feed_is_scanned_in_one_request() -> None:
    h = Harness(0)

    await h.poller.tick()

    assert (h.feed.pages_read, h.poller.scanning) == ([1], False)


# ---------- between full scans: the tail ----------


async def test_after_the_scan_only_the_last_two_pages_are_polled() -> None:
    h = Harness(120)
    await h.scan_fully()
    new = h.feed.append(2)

    report = await h.poller.tick()

    assert h.feed.pages_read == [2, 3]
    assert set(new) <= h.ingestion.seen
    assert report.ingested.created == 2


async def test_new_ndrs_spilling_onto_a_new_page_are_followed() -> None:
    h = Harness(149)
    await h.scan_fully()
    h.feed.append(3)  # 152: page 4 now exists

    await h.poller.tick()

    assert h.feed.pages_read == [2, 3, 4]
    assert h.ingestion.seen == set(h.feed.open)


async def test_a_tail_that_moved_left_past_our_pages_is_found_again() -> None:
    h = Harness(101)  # 3 pages; the tail poll would start at page 2
    await h.scan_fully()
    h.feed.close(h.feed.open[:60])  # 41 left: everything fits on page 1
    new = h.feed.append(1)

    await h.poller.tick()

    assert h.feed.pages_read == [2, 1]  # page 2 came back empty: re-read the real tail
    assert set(new) <= h.ingestion.seen


async def test_a_tail_poll_out_of_budget_is_retried_next_tick_without_an_error() -> None:
    h = Harness(120)
    await h.scan_fully()
    new = h.feed.append(1)
    h.feed.budget = 0

    report = await h.poller.tick()

    assert report.paused
    h.feed.budget = None
    await h.poller.tick()
    assert set(new) <= h.ingestion.seen


async def test_items_the_page_dropped_as_malformed_are_reported_as_skipped() -> None:
    h = Harness(1)
    h.feed.malformed_per_page = 1

    report = await h.poller.tick()

    # One read: the only page (it showed the whole feed, so the scan ends there).
    assert (report.ingested.created, report.ingested.skipped) == (1, 1)


async def test_the_tick_log_carries_counts_only(caplog: pytest.LogCaptureFixture) -> None:
    h = Harness(2)
    caplog.set_level("INFO", logger="app.services.ndr_feed")

    await h.poller.tick()

    [record] = [r for r in caplog.records if r.name == "app.services.ndr_feed"]
    assert (record.ndr_pages, record.ndr_created, record.ndr_skipped) == (1, 2, 0)
    logged = record.getMessage() + repr(record.__dict__)
    for private in (ndr_id(0), fake.SYNTHETIC_NAME, fake.SYNTHETIC_PHONE, fake.SYNTHETIC_LINE1):
        assert private not in logged
