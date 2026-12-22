"""Fixtures for the data plane: in-memory OLTP + a tmp-file DuckDB seeded with
ETL-shaped rows.

This is where the DuckDB-backed market tests live now. They used to sit in
kactus-fin's suite because kactus-fin held the storage handle; after the split
it holds none, and a test there could not seed one without re-introducing the
dependency the whole phase exists to remove.

``ASGITransport`` does not run lifespan, so the fixtures publish the runtime
directly instead of going through ``build_runtime`` (which would build a real
DNSE client and start a scheduler). The STOCK provider here talks to a
``DnseClient`` over ``httpx.MockTransport``, so the signing, parsing and unit
scaling run for real and only the network is fake.
"""

from __future__ import annotations

from datetime import datetime

import httpx
import pandas as pd
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kactus_common.database.oltp import session as session_mod
from kactus_common.database.oltp.models import Base
from kactus_common.database.oltp.session import DatabaseSessionManager
from kactus_common.portfolio.const import AssetType
from kactus_data.portfolio.provider import StockAssetProvider
from kactus_data.sources.gold.history_tables import GOLD_PRICE_HISTORY_TABLE
from kactus_data.sources.gold.portfolio_tables import GOLD_PRICE_BOARD_TABLE
from kactus_data.sources.stock.dnse import DnseStockSource
from kactus_data.sources.stock.portfolio_tables import STOCK_PRICE_BOARD_TABLE
from kactus_data.sources.stock.tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE
from kactus_data.storage.duckdb import DuckDBStorage
from kactus_data.util.time import to_event_dt
from kactus_stock_vn.dnse import DnseClient

TEST_DB_URL = "sqlite+aiosqlite://"
SERVICE_TOKEN = "test-service-token"


def _fake_dnse(request: httpx.Request) -> httpx.Response:
    """Answer DNSE's four market-data routes from memory.

    Prices are in DNSE's unit (thousands of VND); the source scales them, so
    ``25.5`` here is stored as ``25500``.
    """
    parts = request.url.path.strip("/").split("/")
    if parts[:1] == ["price"] and parts[-1] == "secdef":
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": parts[1],
                    "boardId": "G1",
                    "basicPrice": 25.0,
                    "ceilingPrice": 26.0,
                    "floorPrice": 24.0,
                }
            ],
        )
    if parts[-2:] == ["trades", "latest"]:
        return httpx.Response(
            200,
            json={
                "trades": [{"symbol": parts[1], "boardId": "G1", "matchPrice": 25.5}]
            },
        )
    if parts == ["market", "instruments"]:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "symbol": "FPT",
                        "marketId": "STO",
                        "securityGroupId": "ST",
                        "name": "FPT Corp",
                        "indexName": ["VN30"],
                    }
                ],
                "total": 1,
            },
        )
    if parts == ["price", "ohlc"]:
        return httpx.Response(200, json={"t": [], "nextTime": 0})
    return httpx.Response(404, json={"message": "not found"})


def fake_dnse_source() -> DnseStockSource:
    return DnseStockSource(
        DnseClient("key", "secret", transport=httpx.MockTransport(_fake_dnse))
    )


def _gold_history_frame(now: datetime) -> pd.DataFrame:
    """Three series over ``gold_price_history``, all 15 columns, table order.

    ``999`` is served by two feeds at different prices and different depths —
    the shape that makes ``source`` part of the series identity rather than a
    label. ``XAU`` fills ``close`` instead of ``buy``/``sell``, as the importer
    does for world gold.
    """
    columns = [c.name for c in GOLD_PRICE_HISTORY_TABLE.columns]

    def row(*, code, day, source, unit, buy=None, sell=None, close=None) -> dict:
        date = f"2026-07-{day:02d}"
        return {
            "code": code,
            "date": datetime.fromisoformat(date).date(),
            "buy_price": buy,
            "sell_price": sell,
            "open": None,
            "high": None,
            "low": None,
            "close": close,
            "unit": unit,
            "source": source,
            "location": None,
            "gold_type": None,
            "updated_at": now,
            "imported_at": now,
            "event_dt": to_event_dt(date),
        }

    rows = (
        [
            row(
                code="999",
                day=20 + i,
                source="mihong",
                unit="VND/luong",
                buy=118_000_000.0 + i,
                sell=119_500_000.0 + i,
            )
            for i in range(3)
        ]
        + [
            row(
                code="999",
                day=20 + i,
                source="sjc",
                unit="VND/luong",
                buy=118_500_000.0 + i,
                sell=120_000_000.0 + i,
            )
            for i in range(5)
        ]
        + [
            row(
                code="XAU",
                day=20 + i,
                source="yahoo",
                unit="USD/oz",
                close=4037.6999 + i,
            )
            for i in range(2)
        ]
    )
    return pd.DataFrame(rows, columns=columns)


@pytest.fixture
def service_token() -> str:
    """The token the fixtures configure — a fixture, not an import.

    Test directories carry no ``__init__.py``, so ``from .conftest import ...``
    is not available to sibling modules.
    """
    return SERVICE_TOKEN


@pytest_asyncio.fixture
async def db():
    manager = DatabaseSessionManager(database_url=TEST_DB_URL)
    async with manager.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield manager
    async with manager.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await manager.close()


@pytest.fixture
def storage(tmp_path) -> DuckDBStorage:
    """A DuckDB file seeded with one row per market table."""
    store = DuckDBStorage(str(tmp_path / "market.duckdb"))
    now = datetime(2026, 7, 24, 9, 30)

    store.store(
        GOLD_PRICE_BOARD_TABLE,
        pd.DataFrame(
            [
                {
                    "code": "SJC",
                    "buy_price": 121_000_000.0,
                    "sell_price": 123_000_000.0,
                    "unit": "VND/luong",
                    "source": "sjc",
                    "crawled_at": now,
                    "raw_json": "{}",
                },
                # 999 is quoted by BOTH sources — the board is keyed
                # (code, source), so they coexist as separate rows with
                # different prices.
                {
                    "code": "999",
                    "buy_price": 118_000_000.0,
                    "sell_price": 119_500_000.0,
                    "unit": "VND/luong",
                    "source": "mihong",
                    "crawled_at": now,
                    "raw_json": "{}",
                },
                {
                    "code": "999",
                    "buy_price": 118_500_000.0,
                    "sell_price": 120_000_000.0,
                    "unit": "VND/luong",
                    "source": "sjc",
                    "crawled_at": now,
                    "raw_json": "{}",
                },
                {
                    "code": "XAU",
                    "buy_price": 4037.6999,
                    "sell_price": 4037.6999,
                    "unit": "USD/oz",
                    "source": "yahoo",
                    "crawled_at": now,
                    "raw_json": "{}",
                },
            ]
        ),
    )
    # History: two series share code "999" (sjc vs mihong), which is what makes
    # `source` load-bearing on both the filter and the catalogue. Mihong's
    # window is deliberately shorter so a per-source point count is observable.
    #
    # Built through `_history_row` rather than sparse dicts: DuckDB inserts are
    # positional (`INSERT … SELECT *`), so every row must carry all 15 columns
    # in table order — a dict missing `open`/`high`/`low` does not become NULL,
    # it shifts every following value one column left.
    store.store(GOLD_PRICE_HISTORY_TABLE, _gold_history_frame(now))
    store.store(
        STOCK_LISTING_TABLE,
        pd.DataFrame(
            [
                {
                    "symbol": "FPT",
                    "organ_name": "FPT Corp",
                    "source": "DNSE",
                    "synced_at": now,
                },
                {
                    "symbol": "VNM",
                    "organ_name": "Vinamilk",
                    "source": "DNSE",
                    "synced_at": now,
                },
            ]
        ),
    )
    store.store(
        STOCK_PRICE_BOARD_TABLE,
        pd.DataFrame(
            [
                {
                    "symbol": "FPT",
                    "match_price": 110.0,
                    "ref_price": 100.0,
                    "ceiling": 107.0,
                    "floor": 93.0,
                    "accumulated_volume": 1_000_000.0,
                    "source": "DNSE",
                    "crawled_at": now,
                    "raw_json": "{}",
                }
            ]
        ),
    )
    store.store(
        STOCK_OHLCV_TABLE,
        pd.DataFrame(
            [
                {
                    "symbol": "FPT",
                    "time": datetime(2026, 7, day, 15, 0),
                    "interval": "1D",
                    "open": 100.0 + day,
                    "high": 102.0 + day,
                    "low": 99.0 + day,
                    "close": 101.0 + day,
                    "volume": 1000.0 * day,
                    "source": "DNSE",
                    "event_dt": to_event_dt(datetime(2026, 7, day, 15, 0)),
                }
                for day in (20, 21, 22)
            ]
        ),
    )
    return store


@pytest_asyncio.fixture
async def app(db, storage, tmp_path):
    from kactus_common.config import clear_settings, register_settings
    from kactus_data_plane.app import create_app
    from kactus_data_plane.config import Settings
    from kactus_data_plane.runtime import DataRuntime, set_runtime
    from kactus_data_plane.symbol_provider import WatchlistSymbolProvider

    register_settings(
        Settings(
            enable_portfolio_scheduler=False,
            db_path=str(tmp_path / "market.duckdb"),
            internal_service_token=SERVICE_TOKEN,
        )
    )
    session_mod._db = db

    providers = {AssetType.STOCK: StockAssetProvider(storage, fake_dnse_source())}
    set_runtime(
        DataRuntime(
            db=db,
            providers=providers,
            storage=storage,
            symbol_provider=WatchlistSymbolProvider(db),
            scheduler=None,
        )
    )

    yield create_app()

    set_runtime(None)
    session_mod._db = None
    clear_settings()


@pytest_asyncio.fixture
async def client(app):
    """A client that holds the service token — the normal caller."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"X-Service-Token": SERVICE_TOKEN},
    ) as c:
        yield c


@pytest_asyncio.fixture
async def anon_client(app):
    """A client with no token — stands in for anything else on the network."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
