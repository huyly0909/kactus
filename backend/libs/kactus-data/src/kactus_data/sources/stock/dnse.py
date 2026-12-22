"""DNSE-backed stock source — price board, candles and the listed catalog.

Wraps :class:`kactus_stock_vn.dnse.DnseClient` (signed OpenAPI V2) and maps
its payloads onto the stable DuckDB shapes in :mod:`.tables` /
:mod:`.portfolio_tables`. Every public method returns a frame whose columns
match the target table exactly (positional INSERT).

Units are normalised here, once, on the way in:

* every DNSE price is **thousands of VND** → ×1000 to absolute VND;
* ``trades/latest.totalVolumeTraded`` is in lots → × ``TRADE_VOLUME_LOT``
  (candle volume is already in shares);
* candle ``t`` is UTC unix → native ``time`` is the Vietnam wall-clock it
  denotes (a calendar day for daily/weekly bars) and ``event_dt`` is derived
  from it, as for every other OLAP table.

One symbol failing (a 404, a 5xx) is logged and skipped; a rate-limit/quota
error stops the loop and surfaces as :class:`RateLimitedError` carrying the
rows already fetched — every remaining call would hit the same wall. An auth
or missing-key error propagates as is: nothing after it can succeed either.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
from kactus_common.database.duckdb.schema import Table
from kactus_common.datetimes import VN_TZ, utcnow_naive
from kactus_data.config import DataSettings
from kactus_data.exceptions import RateLimitedError
from kactus_data.util.frame import to_table_df
from kactus_data.util.time import to_event_dt_series
from kactus_stock_vn.const import CRAWLED_INTERVALS, OHLCVInterval
from kactus_stock_vn.dnse import (
    DnseAuthError,
    DnseClient,
    DnseError,
    DnseNotConfiguredError,
    DnseOhlc,
    DnseRateLimitError,
)
from kactus_stock_vn.dnse.const import (
    LISTED_SECURITY_GROUPS,
    MARKET_EXCHANGE,
    PRICE_UNIT_VND,
    RESOLUTION,
    TRADE_VOLUME_LOT,
)
from loguru import logger

from .portfolio_tables import STOCK_PRICE_BOARD_TABLE
from .tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE

SOURCE = "DNSE"

#: How far back the scheduled OHLCV crawl re-pulls. DNSE serves
#: split/dividend-adjusted history, so re-reading a long window every day keeps
#: stored bars consistent after a corporate action instead of leaving a step
#: at the last crawl boundary. One request per symbol × interval either way.
OHLCV_LOOKBACK_DAYS = 3 * 365

#: Index memberships promoted to catalog ``tags`` — the crawl baseline
#: (``symbol_provider``) selects on exactly these. The full list rides in
#: ``meta_json.indices``.
CATALOG_INDEX_TAGS: tuple[str, ...] = ("VN30", "VN100")

#: Daily and weekly bars are dated, not timed: DNSE stamps them at varying
#: UTC hours (``00:00Z`` or ``02:00Z``), so they are normalised to the day.
_DATED_INTERVALS = frozenset({OHLCVInterval.D1, OHLCVInterval.W1})


def build_dnse_client(settings: DataSettings) -> DnseClient:
    """The one place a DNSE client is built from settings (key may be empty)."""
    return DnseClient(
        settings.dnse_api_key,
        settings.dnse_api_secret,
        base_url=settings.dnse_base_url,
    )


def _vnd(value: Decimal | None) -> Decimal | None:
    return None if value is None else value * PRICE_UNIT_VND


def _bar_time(ts: int, interval: OHLCVInterval) -> datetime:
    """Native candle time — Vietnam wall-clock, naive, like the KBS rows."""
    local = datetime.fromtimestamp(ts, UTC).astimezone(VN_TZ).replace(tzinfo=None)
    if interval in _DATED_INTERVALS:
        return local.replace(hour=0, minute=0, second=0, microsecond=0)
    return local


def _ohlcv_rows(symbol: str, interval: OHLCVInterval, bars: DnseOhlc) -> list[dict]:
    rows: dict[datetime, dict] = {}
    columns = zip(
        bars.time, bars.open, bars.high, bars.low, bars.close, bars.volume, strict=False
    )
    for ts, o, h, low, c, v in columns:
        when = _bar_time(ts, interval)
        # Later wins: two stamps for one day collapse onto the PK.
        rows[when] = {
            "symbol": symbol,
            "time": when,
            "interval": str(interval),
            "open": _vnd(o),
            "high": _vnd(h),
            "low": _vnd(low),
            "close": _vnd(c),
            "volume": v,
            "source": SOURCE,
        }
    return list(rows.values())


class DnseStockSource:
    """Fetch + normalise DNSE market data for a list of symbols."""

    name = SOURCE

    def __init__(
        self,
        client: DnseClient,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.client = client
        self._clock = clock or (lambda: datetime.now(UTC))

    # ---------------------------------------------------------------- loop
    def _per_symbol(
        self, codes: list[str], fetch: Callable[[str], list[dict]], table: Table
    ) -> pd.DataFrame:
        rows: list[dict] = []
        for i, code in enumerate(codes):
            symbol = str(code).upper()
            try:
                rows.extend(fetch(symbol))
            except DnseRateLimitError as ex:
                logger.warning(
                    f"{table.name}: DNSE rate limited at {symbol} "
                    f"({i}/{len(codes)} done): {ex}"
                )
                raise RateLimitedError(
                    done=i, total=len(codes), df=self._frame(rows, table)
                ) from ex
            except (DnseAuthError, DnseNotConfiguredError):
                raise
            except DnseError as ex:
                logger.warning(f"{table.name} fetch failed for {symbol}: {ex}")
        return self._frame(rows, table)

    @staticmethod
    def _frame(rows: list[dict], table: Table) -> pd.DataFrame:
        df = to_table_df(rows, table)
        if table is STOCK_OHLCV_TABLE and not df.empty:
            df["event_dt"] = to_event_dt_series(df["time"])
        return df

    # ---------------------------------------------------------- price board
    def price_board(self, codes: list[str]) -> pd.DataFrame:
        """Latest quote per symbol: session refs (secdef) + last match."""
        now = utcnow_naive()

        def _fetch(symbol: str) -> list[dict]:
            secdef = self.client.secdef(symbol)
            trade = self.client.latest_trade(symbol)
            if secdef is None and trade is None:
                logger.debug(f"DNSE has no board for {symbol}")
                return []
            volume = trade.total_volume_traded if trade else None
            raw = {
                "secdef": (
                    secdef.model_dump(mode="json", by_alias=True) if secdef else None
                ),
                "trade": (
                    trade.model_dump(mode="json", by_alias=True) if trade else None
                ),
            }
            return [
                {
                    "symbol": symbol,
                    "match_price": _vnd(trade.match_price) if trade else None,
                    "ref_price": _vnd(secdef.basic_price) if secdef else None,
                    "ceiling": _vnd(secdef.ceiling_price) if secdef else None,
                    "floor": _vnd(secdef.floor_price) if secdef else None,
                    "accumulated_volume": (
                        None if volume is None else volume * TRADE_VOLUME_LOT
                    ),
                    "source": SOURCE,
                    "crawled_at": now,
                    "raw_json": json.dumps(raw, default=str, ensure_ascii=False),
                }
            ]

        return self._per_symbol(codes, _fetch, STOCK_PRICE_BOARD_TABLE)

    # --------------------------------------------------------------- candles
    def ohlcv(
        self,
        codes: list[str],
        *,
        intervals: tuple[OHLCVInterval, ...] = CRAWLED_INTERVALS,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """Candles for ``codes`` × ``intervals`` over ``[start, end]`` (UTC).

        Defaults to the last :data:`OHLCV_LOOKBACK_DAYS` up to now.
        """
        end = end or self._clock()
        start = start or end - timedelta(days=OHLCV_LOOKBACK_DAYS)
        lo, hi = int(start.timestamp()), int(end.timestamp())

        def _fetch(symbol: str) -> list[dict]:
            rows: list[dict] = []
            for interval in intervals:
                bars = self.client.ohlc(
                    symbol, resolution=RESOLUTION[interval], start=lo, end=hi
                )
                rows.extend(_ohlcv_rows(symbol, interval, bars))
            return rows

        return self._per_symbol(codes, _fetch, STOCK_OHLCV_TABLE)

    # --------------------------------------------------------------- catalog
    def catalog(self) -> list[dict]:
        """Listed shares + ETFs on HOSE/HNX/UPCOM, as catalog entries.

        Returns ``SupportedAssetService.upsert_many`` entries:
        ``{code, name, tags, meta_json}``. Derivatives and bond boards
        (``DVX``/``HCX``) are skipped — no watchlist holds them.
        """
        entries: dict[str, dict] = {}
        for group in LISTED_SECURITY_GROUPS:
            for inst in self.client.instruments(security_group_id=group):
                exchange = MARKET_EXCHANGE.get(inst.market_id or "")
                if exchange is None:
                    continue
                indices = sorted(inst.index_name or [])
                entries[inst.symbol.upper()] = {
                    "code": inst.symbol.upper(),
                    "name": inst.name or inst.short_name,
                    "tags": [t for t in CATALOG_INDEX_TAGS if t in indices],
                    "meta_json": {
                        "exchange": exchange,
                        "market_id": inst.market_id,
                        "security_group": inst.security_group_id,
                        "listed_date": inst.listed_date,
                        "indices": indices,
                        "source": SOURCE,
                    },
                }
        return list(entries.values())

    @staticmethod
    def listing_frame(entries: list[dict]) -> pd.DataFrame:
        """Catalog entries → ``stock_listing`` rows (the stock list page)."""
        now = utcnow_naive()
        rows = [
            {
                "symbol": e["code"],
                "organ_name": e.get("name"),
                "source": SOURCE,
                "synced_at": now,
            }
            for e in entries
        ]
        return to_table_df(rows, STOCK_LISTING_TABLE)
