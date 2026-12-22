"""Coverage for providers (stock+gold), the scheduler, catalog sync and the
portfolio CLI — all without network access (stock via the fake DNSE in
``conftest.py``)."""

from __future__ import annotations

import pytest
import pytest_asyncio
from kactus_common.database.oltp.models import Base
from kactus_common.database.oltp.session import DatabaseSessionManager
from kactus_common.portfolio.const import AssetType, CrawlKind
from kactus_common.portfolio.service import SupportedAssetService
from kactus_data.jobs.crawl import sync_catalog
from kactus_data.jobs.scheduler import build_scheduler
from kactus_data.portfolio.provider import (
    GoldAssetProvider,
    StockAssetProvider,
    build_providers,
)
from kactus_data.schemas import SyncDataResponse
from kactus_data.storage.duckdb import DuckDBStorage


@pytest_asyncio.fixture
async def db():
    manager = DatabaseSessionManager(database_url="sqlite+aiosqlite://")
    async with manager.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield manager
    await manager.close()


@pytest.fixture
def storage(tmp_path):
    return DuckDBStorage(str(tmp_path / "src.duckdb"))


# ------------------------------------------------------------------- providers
def test_stock_provider_fetch_catalog(storage, fake_dnse):
    fake_dnse.instruments["ST"] = [
        {"symbol": "FPT", "marketId": "STO", "securityGroupId": "ST", "name": "FPT"},
        {"symbol": "VCB", "marketId": "STO", "securityGroupId": "ST", "name": "VCB"},
    ]
    provider = StockAssetProvider(storage, fake_dnse.source())
    assert {e["code"] for e in provider.fetch_catalog()} == {"FPT", "VCB"}


def test_stock_provider_has_no_retired_kinds(storage, fake_dnse):
    """Quotes and candles only — news/ratios/events left with vnstock."""
    provider = StockAssetProvider(storage, fake_dnse.source())
    assert provider.supported_kinds() == {CrawlKind.QUOTES, CrawlKind.OHLCV}
    assert provider.crawl(CrawlKind.CATALOG, ["FPT"]) == 0
    assert fake_dnse.calls == []


class FakeMihong:
    """mihong stub — quotes VND/chỉ, so the provider must scale ×10."""

    name = "mihong"

    def __init__(self, xsrf_token=None):
        self.xsrf_token = xsrf_token

    def sync(self, s, e, code):
        return SyncDataResponse(
            success=True,
            data_source="mihong",
            code=code,
            start_date="",
            end_date="",
            data=[{"buyingPrice": 13657142, "sellingPrice": 13914285}],
            timestamp="",
        )


class DeadSjc:
    """SJC board unreachable (Cloudflare) → provider falls back to mihong."""

    name = "sjc"

    def fetch_board(self):
        return []

    def quote(self, code, board=None):
        return None


class LiveSjc(DeadSjc):
    """SJC board reachable — already VND/lượng, must be stored unscaled."""

    def fetch_board(self):
        return [{"TypeName": "Vàng SJC 1L, 10L, 1KG", "BranchName": "Hồ Chí Minh"}]

    def quote(self, code, board=None):
        if str(code).upper() != "SJC":
            return None
        return {"buy_price": 134500000.0, "sell_price": 139500000.0, "raw": {}}


class DualSjc(LiveSjc):
    """SJC quoting both its products — the bar (SJC) and the ring (999).

    Real sjc.com.vn does this; mihong quotes 999 too, which is exactly the
    pair the ``(code, source)`` board keys must keep apart.
    """

    def quote(self, code, board=None):
        if str(code).upper() == "SJC":
            return {"buy_price": 134500000.0, "sell_price": 139500000.0, "raw": {}}
        if str(code).upper() == "999":
            return {"buy_price": 138500000.0, "sell_price": 142500000.0, "raw": {}}
        return None


class FakeYahoo:
    """World-gold stub — quotes USD/oz, so the row must NOT be scaled."""

    name = "yahoo"

    def latest(self):
        return {
            "date": "2026-07-24",
            "close": 4037.6999,
            "open": 4020.0,
            "high": 4041.0,
            "low": 4015.0,
        }


class DeadYahoo(FakeYahoo):
    def latest(self):
        return None


def _patch_gold(monkeypatch, sjc_cls, yahoo_cls=FakeYahoo):
    monkeypatch.setattr("kactus_data.portfolio.provider.MihongGoldSource", FakeMihong)
    monkeypatch.setattr("kactus_data.portfolio.provider.SjcGoldSource", sjc_cls)
    monkeypatch.setattr("kactus_data.portfolio.provider.YahooGoldSource", yahoo_cls)


def test_gold_provider_prefers_sjc_official(monkeypatch, storage):
    """sjc.com.vn is the issuer reference — it wins over mihong."""
    _patch_gold(monkeypatch, LiveSjc)
    provider = GoldAssetProvider(storage)
    assert {e["code"] for e in provider.fetch_catalog()} >= {"SJC", "999"}
    assert provider.crawl(CrawlKind.QUOTES, ["SJC"]) == 1
    rows = provider.read(CrawlKind.QUOTES, ["SJC"])
    assert rows[0]["code"] == "SJC"
    assert rows[0]["buy_price"] == 134500000.0
    assert rows[0]["source"] == "sjc"


def test_gold_provider_falls_back_to_mihong_scaled(monkeypatch, storage):
    """SJC down → mihong takes over, VND/chỉ scaled ×10 to VND/lượng."""
    _patch_gold(monkeypatch, DeadSjc)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["SJC"]) == 1
    rows = provider.read(CrawlKind.QUOTES, ["SJC"])
    assert rows[0]["buy_price"] == 136571420.0  # 13,657,142 × 10
    assert rows[0]["sell_price"] == 139142850.0
    assert rows[0]["source"] == "mihong"


def test_gold_provider_no_token_required(monkeypatch, storage):
    """Regression: gold used to be skipped without an XSRF token."""
    _patch_gold(monkeypatch, DeadSjc)
    assert (
        GoldAssetProvider(storage, xsrf_token="").crawl(CrawlKind.QUOTES, ["SJC"]) == 1
    )


def test_gold_board_keeps_both_sources_for_999(monkeypatch, storage):
    """SJC-999 and Mihong-999 are different products — the board keeps both.

    Regression: with PK ``code`` alone the upsert deleted by code, so a
    mihong sync was silently overwritten by SJC and users saw ``source=sjc``
    on a row they had just synced from mihong.
    """
    _patch_gold(monkeypatch, DualSjc)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["999"]) == 2

    board = storage.query("SELECT * FROM gold_price_board")
    assert set(zip(board["code"], board["source"])) == {
        ("999", "sjc"),
        ("999", "mihong"),
    }
    by_source = {r["source"]: r for r in board.to_dict(orient="records")}
    assert float(by_source["sjc"]["buy_price"]) == 138500000.0
    assert float(by_source["mihong"]["buy_price"]) == 136571420.0  # ×10 scaled


def test_gold_read_collapses_to_one_quote_per_code(monkeypatch, storage):
    """A portfolio holding of "999" is one position — read() returns one row.

    Ties on ``crawled_at`` (the normal case: one crawl stamps every row with
    the same instant) go to SJC, the issuer reference.
    """
    _patch_gold(monkeypatch, DualSjc)
    provider = GoldAssetProvider(storage)
    provider.crawl(CrawlKind.QUOTES, ["999"])

    rows = provider.read(CrawlKind.QUOTES, ["999"])
    assert len(rows) == 1
    assert rows[0]["source"] == "sjc"


def test_gold_read_prefers_the_fresher_source(monkeypatch, storage):
    """Freshest wins — that is what keeps mihong acting as the SJC fallback.

    mihong no longer overwrites SJC's row, so "SJC is stale because Cloudflare
    blocked us" has to be expressed by ``crawled_at`` instead.
    """
    _patch_gold(monkeypatch, DualSjc)
    provider = GoldAssetProvider(storage)
    provider.crawl(CrawlKind.QUOTES, ["999"])
    # Age SJC's row by an hour, leaving mihong's as the only recent quote.
    storage.query(
        "UPDATE gold_price_board SET crawled_at = crawled_at - INTERVAL 1 HOUR "
        "WHERE code = '999' AND source = 'sjc'"
    )

    rows = provider.read(CrawlKind.QUOTES, ["999"])
    assert len(rows) == 1
    assert rows[0]["source"] == "mihong"


def test_gold_provider_skips_unsupported_and_kinds(monkeypatch, storage):
    """DOJI/PNJ have no feed on either source; OHLCV is not a gold kind."""
    _patch_gold(monkeypatch, DeadSjc)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["DOJI", "PNJ"]) == 0
    assert provider.crawl(CrawlKind.OHLCV, ["SJC"]) == 0
    assert provider.crawl(CrawlKind.QUOTES, []) == 0


def test_gold_rows_record_their_price_unit(monkeypatch, storage):
    """The board mixes VND/lượng and USD/oz — each row must say which."""
    _patch_gold(monkeypatch, LiveSjc)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["SJC", "XAU"]) == 2

    by_code = {r["code"]: r for r in provider.read(CrawlKind.QUOTES, ["SJC", "XAU"])}
    assert by_code["SJC"]["unit"] == "VND/luong"
    assert by_code["XAU"]["unit"] == "USD/oz"


def test_gold_provider_crawls_world_gold_unscaled(monkeypatch, storage):
    """XAU comes from Yahoo in USD/oz — the ×10 chỉ→lượng scaling must not apply."""
    _patch_gold(monkeypatch, DeadSjc)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["XAU"]) == 1

    row = provider.read(CrawlKind.QUOTES, ["XAU"])[0]
    assert row["source"] == "yahoo"
    # World gold has no bid/ask on the chart API, so both sides carry the close.
    assert float(row["buy_price"]) == pytest.approx(4037.6999)
    assert float(row["sell_price"]) == pytest.approx(4037.6999)


def test_gold_provider_survives_yahoo_outage(monkeypatch, storage):
    """A dead Yahoo drops XAU but must not take the domestic codes down."""
    _patch_gold(monkeypatch, LiveSjc, yahoo_cls=DeadYahoo)
    provider = GoldAssetProvider(storage)
    assert provider.crawl(CrawlKind.QUOTES, ["SJC", "XAU"]) == 1
    assert [r["code"] for r in provider.read(CrawlKind.QUOTES, ["SJC", "XAU"])] == [
        "SJC"
    ]


def test_gold_catalog_lists_enabled_codes(monkeypatch, storage):
    """The catalog is exactly the three wired codes — DOJI/PNJ were dropped."""
    _patch_gold(monkeypatch, LiveSjc)
    catalog = {e["code"]: e for e in GoldAssetProvider(storage).fetch_catalog()}

    assert set(catalog) == {"SJC", "999", "XAU"}
    for code in ("SJC", "999", "XAU"):
        assert catalog[code]["meta_json"]["enabled"] is True
        assert "disabled" not in catalog[code]["tags"]
        assert catalog[code]["is_crawlable"] is True

    assert catalog["XAU"]["meta_json"]["unit"] == "USD/oz"
    assert catalog["SJC"]["meta_json"]["unit"] == "VND/luong"


def test_build_providers_registry(storage, fake_dnse):
    providers = build_providers(storage, dnse=fake_dnse.client(), mihong_token="t")
    assert set(providers) == {AssetType.STOCK, AssetType.GOLD}
    assert AssetType.COIN not in providers  # deferred


def test_build_providers_without_a_client_still_boots(storage):
    """No DNSE client handed in → an unconfigured one; gold is unaffected."""
    providers = build_providers(storage)
    stock = providers[AssetType.STOCK]
    assert stock.source.client.configured is False
    assert AssetType.GOLD in providers


# ------------------------------------------------------------------- scheduler
@pytest.mark.asyncio
async def test_build_scheduler_registers_jobs(db):
    scheduler = build_scheduler(db=db)
    ids = {j.id for j in scheduler.get_jobs()}
    assert ids == {"crawl_quotes", "crawl_ohlcv", "sync_catalog"}


# ------------------------------------------------------------------- jobs
@pytest.mark.asyncio
async def test_sync_catalog_upserts(db, storage, fake_dnse):
    fake_dnse.instruments["ST"] = [
        {"symbol": "FPT", "marketId": "STO", "securityGroupId": "ST"},
        {"symbol": "VCB", "marketId": "STO", "securityGroupId": "ST"},
    ]
    providers = {AssetType.STOCK: StockAssetProvider(storage, fake_dnse.source())}
    out = await sync_catalog(db=db, providers=providers, asset_types=[AssetType.STOCK])
    assert out[str(AssetType.STOCK)] == 2
    async with db.get_session() as session:
        found = await SupportedAssetService.search(session, asset_type=AssetType.STOCK)
    assert {a.code for a in found} == {"FPT", "VCB"}


@pytest.mark.asyncio
async def test_sync_catalog_one_failure_does_not_block_the_rest(
    monkeypatch, db, storage, fake_dnse
):
    """No DNSE key must not cost gold its catalog — the failure still surfaces."""
    _patch_gold(monkeypatch, LiveSjc)
    providers = {
        AssetType.STOCK: StockAssetProvider(
            storage, fake_dnse.source(api_key="", api_secret="")
        ),
        AssetType.GOLD: GoldAssetProvider(storage),
    }
    with pytest.raises(RuntimeError, match="STOCK: DNSE API key/secret not configured"):
        await sync_catalog(db=db, providers=providers)
    async with db.get_session() as session:
        gold = await SupportedAssetService.search(session, asset_type=AssetType.GOLD)
    assert {a.code for a in gold} == {"SJC", "999", "XAU"}


# ------------------------------------------------------------------- CLI
def test_cli_crawl_and_sync(monkeypatch):
    import kactus_data.cli.portfolio as pcli
    from typer.testing import CliRunner

    class FakeProvider:
        def supported_kinds(self):
            return {CrawlKind.QUOTES}

        def crawl(self, kind, codes):
            return len(codes)

    async def fake_sync_catalog(**kwargs):
        return {"STOCK": 5}

    providers = {AssetType.STOCK: FakeProvider()}
    monkeypatch.setattr(pcli, "_bootstrap", lambda: (None, providers))
    monkeypatch.setattr(pcli, "sync_catalog", fake_sync_catalog)

    runner = CliRunner()
    r = runner.invoke(pcli.cli, ["crawl", "--kind", "quotes", "--codes", "FPT,VCB"])
    assert r.exit_code == 0
    assert "2" in r.stdout

    r = runner.invoke(pcli.cli, ["sync-catalog", "--asset-type", "stock"])
    assert r.exit_code == 0

    # Empty codes is rejected.
    r = runner.invoke(pcli.cli, ["crawl", "--codes", " "])
    assert r.exit_code == 1

    # A kind the provider does not crawl is rejected.
    r = runner.invoke(pcli.cli, ["crawl", "--kind", "ohlcv", "--codes", "FPT"])
    assert r.exit_code == 1

    # A retired kind is not a choice at all (usage error, not a traceback).
    r = runner.invoke(pcli.cli, ["crawl", "--kind", "news", "--codes", "FPT"])
    assert r.exit_code == 2
