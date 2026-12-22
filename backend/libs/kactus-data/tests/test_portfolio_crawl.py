"""Tests for the portfolio crawl layer — queue-backed.

Uses the in-memory DNSE from ``conftest.py`` (a real ``DnseClient`` over
``MockTransport``), a tmp-file DuckDB, and in-memory SQLite for the sync queue
— no network.  Every crawl executes as a ``SyncJob``: these tests cover the
handlers, the enqueue dedup, and the dispatcher lifecycle (PENDING → RUNNING →
terminal).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from kactus_common.config import clear_settings, register_settings
from kactus_common.database.oltp.models import Base
from kactus_common.database.oltp.session import DatabaseSessionManager
from kactus_common.events import register_handler
from kactus_common.portfolio.const import AssetType, CrawlKind, CrawlTrigger
from kactus_common.portfolio.crawl_queue import (
    crawl_job_type,
    enqueue_catalog_sync,
    enqueue_crawl_jobs,
)
from kactus_common.portfolio.events import MarketEventName
from kactus_common.sync.const import SyncJobStatus
from kactus_common.sync.model import SyncJob
from kactus_common.sync.service import SyncJobService
from kactus_data.config import DataSettings
from kactus_data.exceptions import RateLimitedError

# Importing the handlers module registers every crawl job type.
from kactus_data.jobs import crawl_handlers  # noqa: F401
from kactus_data.jobs.scheduler import build_scheduler
from kactus_data.jobs.sync_queue import SYNC_HANDLERS, SyncJobDeps, _run_job, _view
from kactus_data.portfolio.provider import StockAssetProvider
from kactus_data.storage.duckdb import DuckDBStorage
from kactus_stock_vn.dnse import DnseNotConfiguredError
from sqlalchemy import select


@pytest.fixture(autouse=True)
def _settings():
    """Handlers read the settings proxy (SSE backend)."""
    register_settings(DataSettings())
    yield
    clear_settings()


@pytest_asyncio.fixture
async def db():
    manager = DatabaseSessionManager(database_url="sqlite+aiosqlite://")
    async with manager.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield manager
    await manager.close()


@pytest.fixture
def storage(tmp_path):
    return DuckDBStorage(str(tmp_path / "test.duckdb"))


def _deps(db, storage, provider) -> SyncJobDeps:
    return SyncJobDeps(db=db, storage=storage, providers={AssetType.STOCK: provider})


async def _get_job(db, job_id: int) -> SyncJob:
    async with db.get_session() as session:
        job = await SyncJob.get(session, job_id)
        assert job is not None
        return job


# ------------------------------------------------------------------- provider
def test_provider_crawl_quotes_roundtrip(storage, fake_dnse):
    provider = StockAssetProvider(storage, fake_dnse.source())
    n = provider.crawl(CrawlKind.QUOTES, ["FPT", "VCB"])
    assert n == 2
    rows = provider.read(CrawlKind.QUOTES, ["FPT"])
    assert len(rows) == 1
    assert rows[0]["symbol"] == "FPT"
    # DNSE quotes thousands of VND → stored as absolute VND, exactly.
    assert rows[0]["match_price"] == 10_000
    assert rows[0]["ref_price"] == 9_500
    assert rows[0]["source"] == "DNSE"


def test_provider_crawl_empty_codes(storage, fake_dnse):
    provider = StockAssetProvider(storage, fake_dnse.source())
    assert provider.crawl(CrawlKind.QUOTES, []) == 0
    assert fake_dnse.calls == []


def test_provider_rate_limit_stores_partial_then_raises(storage, fake_dnse):
    """A mid-crawl rate limit stores what was fetched, then surfaces the hit."""
    fake_dnse.fail["VCB"] = 429
    provider = StockAssetProvider(storage, fake_dnse.source())
    with pytest.raises(RateLimitedError) as exc_info:
        provider.crawl(CrawlKind.QUOTES, ["FPT", "VCB", "ACB"])
    ex = exc_info.value
    assert (ex.done, ex.total) == (1, 3)
    assert ex.rows_stored == 1  # FPT's row landed before the wall
    assert len(provider.read(CrawlKind.QUOTES, ["FPT"])) == 1
    # Nothing after the wall was even asked for.
    assert not any("ACB" in c for c in fake_dnse.calls)


def test_provider_daily_quota_reads_as_rate_limit(storage, fake_dnse):
    """403 "Quota exceeded" is the daily cap, not a bad key — same handling."""
    fake_dnse.fail["FPT"] = 403
    provider = StockAssetProvider(storage, fake_dnse.source())
    with pytest.raises(RateLimitedError) as exc_info:
        provider.crawl(CrawlKind.QUOTES, ["FPT"])
    assert exc_info.value.rows_stored == 0


def test_provider_without_a_key_fails_loudly(storage, fake_dnse):
    provider = StockAssetProvider(storage, fake_dnse.source(api_key="", api_secret=""))
    with pytest.raises(DnseNotConfiguredError):
        provider.crawl(CrawlKind.QUOTES, ["FPT"])


def test_provider_crawls_ohlcv_and_reads_only_quotes(storage, fake_dnse):
    """Candles go through ``crawl()``; ``read()`` serves the board alone."""
    fake_dnse.ohlc[("FPT", "1D")] = {
        "t": [1784505600],  # 2026-07-20T00:00Z
        "o": [100.0],
        "h": [102.0],
        "l": [99.0],
        "c": [101.0],
        "v": [1000],
    }
    provider = StockAssetProvider(storage, fake_dnse.source())
    assert provider.supported_kinds() == {CrawlKind.QUOTES, CrawlKind.OHLCV}
    assert provider.crawl(CrawlKind.OHLCV, ["FPT"]) == 1
    assert provider.read(CrawlKind.OHLCV, ["FPT"]) == []
    df = storage.query("SELECT symbol, interval, close FROM stock_ohlcv")
    assert df.to_dict("records") == [
        {"symbol": "FPT", "interval": "1D", "close": 101_000}
    ]


def test_provider_catalog_refreshes_the_listing(storage, fake_dnse):
    fake_dnse.instruments["ST"] = [
        {"symbol": "FPT", "marketId": "STO", "securityGroupId": "ST", "name": "FPT"}
    ]
    provider = StockAssetProvider(storage, fake_dnse.source())
    entries = provider.fetch_catalog()
    assert [e["code"] for e in entries] == ["FPT"]
    listing = storage.query("SELECT symbol, organ_name, source FROM stock_listing")
    assert listing.to_dict("records") == [
        {"symbol": "FPT", "organ_name": "FPT", "source": "DNSE"}
    ]


# ------------------------------------------------------------------- enqueue
@pytest.mark.asyncio
async def test_enqueue_crawl_jobs_captures_trigger_and_dedups(db):
    async with db.get_session() as session:
        created, existing = await enqueue_crawl_jobs(
            session, kind=CrawlKind.QUOTES, trigger=CrawlTrigger.CRON
        )
    assert {j.job_type for j in created} == {"stock_quotes", "gold_quotes"}
    assert existing == []
    assert all(j.status == str(SyncJobStatus.PENDING) for j in created)
    assert all(j.params["trigger"] == str(CrawlTrigger.CRON) for j in created)

    # Second fire while the first is still live → dedup, no new rows.
    async with db.get_session() as session:
        created2, existing2 = await enqueue_crawl_jobs(
            session, kind=CrawlKind.QUOTES, trigger=CrawlTrigger.CRON
        )
    assert created2 == []
    assert {j.id for j in existing2} == {j.id for j in created}


@pytest.mark.asyncio
async def test_enqueue_with_codes_snapshot(db):
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session,
            kind=CrawlKind.QUOTES,
            codes_by_type={"STOCK": ["FPT"]},
            portfolio_id=42,
        )
    assert [j.job_type for j in created] == ["stock_quotes"]  # gold: no codes
    assert created[0].params == {
        "codes": ["FPT"],
        "trigger": str(CrawlTrigger.MANUAL),
        "portfolio_id": 42,
    }


@pytest.mark.asyncio
async def test_enqueue_catalog_sync_dedups(db):
    async with db.get_session() as session:
        job, created = await enqueue_catalog_sync(session)
        again, created_again = await enqueue_catalog_sync(session)
    assert created is True and created_again is False
    assert again.id == job.id


# ------------------------------------------------------------------- handlers
def test_all_crawl_job_types_have_handlers():
    for jt in ("stock_quotes", "gold_quotes", "stock_ohlcv", "catalog_sync"):
        assert jt in SYNC_HANDLERS, f"no handler registered for {jt}"


def test_retired_job_types_are_not_registered():
    """News/ratios/events left with vnstock; a stale row must not find a handler."""
    for jt in ("stock_news", "stock_ratios", "stock_events"):
        assert jt not in SYNC_HANDLERS


@pytest.mark.asyncio
async def test_dispatched_ohlcv_crawl_succeeds(db, storage, fake_dnse):
    """``stock_ohlcv`` runs end-to-end through the same ``crawl()`` path."""
    for code in ("FPT", "VCB"):
        fake_dnse.ohlc[(code, "1D")] = {
            "t": [1784505600, 1784599200],
            "o": [1, 2],
            "h": [1, 2],
            "l": [1, 2],
            "c": [1, 2],
            "v": [10, 20],
        }
    deps = _deps(db, storage, StockAssetProvider(storage, fake_dnse.source()))
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session, kind=CrawlKind.OHLCV, codes_by_type={"STOCK": ["FPT", "VCB"]}
        )
    assert [j.job_type for j in created] == ["stock_ohlcv"]

    async with db.get_session() as session:
        view = _view(await SyncJobService.claim_next(session))
    await _run_job(deps, view)

    job = await _get_job(db, created[0].id)
    assert job.status == str(SyncJobStatus.SUCCESS), job.message
    # 2 daily bars × 2 symbols; the weekly resolution returned nothing.
    assert job.result == {"total": 2, "rows": 4, "codes": ["FPT", "VCB"]}


@pytest.mark.asyncio
async def test_dispatched_crawl_succeeds_and_emits_event(db, storage, fake_dnse):
    received = []

    @register_handler(MarketEventName.data_refreshed)
    async def _handler(*, event_name, payload):
        received.append(payload)

    deps = _deps(db, storage, StockAssetProvider(storage, fake_dnse.source()))
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session,
            kind=CrawlKind.QUOTES,
            codes_by_type={"STOCK": ["FPT", "VCB"]},
        )
    # Mirror the dispatcher: claim (PENDING → RUNNING, stamps started_at), run.
    async with db.get_session() as session:
        claimed = await SyncJobService.claim_next(session)
        view = _view(claimed)
    await _run_job(deps, view)

    job = await _get_job(db, created[0].id)
    assert job.status == str(SyncJobStatus.SUCCESS)
    assert job.result["rows"] == 2
    assert job.progress_done == job.progress_total == 2
    assert job.started_at is not None and job.finished_at is not None

    # SSE nudge emitted with the crawled codes.
    assert received, "expected a data_refreshed event"
    assert received[-1].kind == "quotes"
    assert set(received[-1].codes) == {"FPT", "VCB"}


@pytest.mark.asyncio
async def test_dispatched_crawl_rate_limit_fails_with_full_reason(
    db, storage, fake_dnse
):
    """A rate limit mid-crawl → job FAILED with the partial story."""
    fake_dnse.fail["VCB"] = 429
    provider = StockAssetProvider(storage, fake_dnse.source())
    deps = _deps(db, storage, provider)
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session,
            kind=CrawlKind.QUOTES,
            codes_by_type={"STOCK": ["FPT", "VCB", "ACB"]},
        )
    await _run_job(deps, _view(created[0]))

    job = await _get_job(db, created[0].id)
    assert job.status == str(SyncJobStatus.FAILED)
    assert "rate limit" in job.message
    assert "1/3" in job.message
    assert "1 partial rows" in job.message
    assert (job.progress_done, job.progress_total) == (1, 3)
    # The partial frame was stored before the failure was recorded.
    assert len(provider.read(CrawlKind.QUOTES, ["FPT"])) == 1


@pytest.mark.asyncio
async def test_dispatched_crawl_without_a_key_fails_with_the_reason(
    db, storage, fake_dnse
):
    """No DNSE key → the stock job FAILS saying so; nothing is half-written."""
    provider = StockAssetProvider(storage, fake_dnse.source(api_key="", api_secret=""))
    deps = _deps(db, storage, provider)
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session, kind=CrawlKind.QUOTES, codes_by_type={"STOCK": ["FPT"]}
        )
    await _run_job(deps, _view(created[0]))

    job = await _get_job(db, created[0].id)
    assert job.status == str(SyncJobStatus.FAILED)
    assert "not configured" in job.message


@pytest.mark.asyncio
async def test_dispatched_crawl_survives_bare_systemexit(db, storage, fake_dnse):
    """A SystemExit outside the paced loop still lands as FAILED, not a dead loop."""

    class ExplodingProvider(StockAssetProvider):
        def crawl(self, kind, codes):
            raise SystemExit("Rate limit exceeded")

    deps = _deps(db, storage, ExplodingProvider(storage, fake_dnse.source()))
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(
            session, kind=CrawlKind.QUOTES, codes_by_type={"STOCK": ["FPT"]}
        )
    await _run_job(deps, _view(created[0]))  # must not raise SystemExit

    job = await _get_job(db, created[0].id)
    assert job.status == str(SyncJobStatus.FAILED)
    assert "aborted by sys.exit" in job.message


@pytest.mark.asyncio
async def test_handler_resolves_codes_from_watchlist(db, storage, fake_dnse):
    """A job enqueued without codes crawls the live watchlist union."""

    class SP:
        async def get_codes_by_type(self):
            return {"STOCK": ["FPT"]}

    deps = _deps(db, storage, StockAssetProvider(storage, fake_dnse.source()))
    deps.symbol_provider = SP()
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(session, kind=CrawlKind.QUOTES)
    stock_job = next(j for j in created if j.job_type == "stock_quotes")
    await _run_job(deps, _view(stock_job))

    job = await _get_job(db, stock_job.id)
    assert job.status == str(SyncJobStatus.SUCCESS)
    assert job.result["codes"] == ["FPT"]


@pytest.mark.asyncio
async def test_handler_empty_watchlist_is_a_clean_success(db, storage, fake_dnse):
    deps = _deps(db, storage, StockAssetProvider(storage, fake_dnse.source()))
    async with db.get_session() as session:
        created, _ = await enqueue_crawl_jobs(session, kind=CrawlKind.QUOTES)
    stock_job = next(j for j in created if j.job_type == "stock_quotes")
    await _run_job(deps, _view(stock_job))

    job = await _get_job(db, stock_job.id)
    assert job.status == str(SyncJobStatus.SUCCESS)
    assert job.result == {"total": 0, "rows": 0, "codes": []}


# ------------------------------------------------------------------- scheduler
@pytest.mark.asyncio
async def test_scheduled_crawl_enqueues_and_dedups(db):
    """A cron fire enqueues PENDING jobs; a re-fire while live is a no-op."""
    scheduler = build_scheduler(db=db)
    job = next(j for j in scheduler.get_jobs() if j.id == "crawl_quotes")

    await job.func(*job.args)
    await job.func(*job.args)  # second fire lands on live jobs → dedup

    async with db.get_session() as session:
        jobs = list((await session.scalars(select(SyncJob))).all())
    by_type = {j.job_type for j in jobs}
    assert by_type == {"stock_quotes", "gold_quotes"}
    assert len(jobs) == 2, "re-fire must not stack duplicate jobs"
    assert all(j.params["trigger"] == str(CrawlTrigger.CRON) for j in jobs)


def test_crawl_job_type_naming():
    assert crawl_job_type(AssetType.STOCK, CrawlKind.QUOTES) == "stock_quotes"
    assert crawl_job_type(AssetType.GOLD, CrawlKind.QUOTES) == "gold_quotes"
