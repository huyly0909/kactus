"""DnseStockSource — DNSE payloads → the stable DuckDB row shapes.

The mapping is where a wrong constant silently corrupts every stored row, so
each test pins one conversion against a hand-computed value: thousands of VND
→ VND, lots → shares, UTC unix → the Vietnam calendar day, and which
instruments make it into the catalog.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from kactus_data.exceptions import RateLimitedError
from kactus_data.sources.stock.dnse import DnseStockSource
from kactus_data.sources.stock.portfolio_tables import STOCK_PRICE_BOARD_TABLE
from kactus_data.sources.stock.tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE
from kactus_stock_vn.const import OHLCVInterval
from kactus_stock_vn.dnse import DnseAuthError

# 2026-07-20T00:00Z and 2026-07-21T02:00Z — DNSE stamps daily bars at either.
MON_00Z = 1784505600
TUE_02Z = 1784599200


def _columns(table) -> list[str]:
    return [c.name for c in table.columns]


# ---------------------------------------------------------------- price board
def test_price_board_scales_to_vnd_and_shares(fake_dnse):
    df = fake_dnse.source().price_board(["fpt"])

    assert list(df.columns) == _columns(STOCK_PRICE_BOARD_TABLE)
    row = df.iloc[0]
    assert row["symbol"] == "FPT"
    assert row["match_price"] == Decimal("10000")
    assert row["ref_price"] == Decimal("9500")
    assert row["ceiling"] == Decimal("10150")
    assert row["floor"] == Decimal("8850")
    # totalVolumeTraded is in lots of 10.
    assert row["accumulated_volume"] == 1000
    assert row["source"] == "DNSE"


def test_price_board_keeps_both_payloads_verbatim(fake_dnse):
    raw = fake_dnse.source().price_board(["FPT"]).iloc[0]["raw_json"]
    assert '"secdef"' in raw and '"trade"' in raw
    # Verbatim means DNSE's unit, not ours.
    assert '"matchPrice": "10.0"' in raw


def test_price_board_before_the_first_match_keeps_the_refs(fake_dnse):
    """Pre-open there is no trade yet — the board row still carries ref/ceil/floor."""
    fake_dnse.trades["FPT"] = None
    row = fake_dnse.source().price_board(["FPT"]).iloc[0]
    assert row["match_price"] is None
    assert row["ref_price"] == Decimal("9500")


def test_price_board_skips_a_symbol_with_no_board_at_all(fake_dnse):
    fake_dnse.secdef["XYZ"] = None
    fake_dnse.trades["XYZ"] = None
    df = fake_dnse.source().price_board(["FPT", "XYZ"])
    assert df["symbol"].tolist() == ["FPT"]


def test_price_board_skips_a_failing_symbol_and_continues(fake_dnse):
    """A 404/5xx on one symbol is that symbol's problem, not the crawl's."""
    fake_dnse.fail["BAD"] = 404
    df = fake_dnse.source().price_board(["BAD", "FPT"])
    assert df["symbol"].tolist() == ["FPT"]


def test_auth_failure_stops_the_crawl(fake_dnse):
    """A rejected key fails every symbol the same way — surface it once."""
    fake_dnse.fail["FPT"] = 401
    with pytest.raises(DnseAuthError):
        fake_dnse.source().price_board(["FPT", "VCB"])


def test_rate_limit_carries_the_rows_already_fetched(fake_dnse):
    fake_dnse.fail["VCB"] = 429
    with pytest.raises(RateLimitedError) as exc_info:
        fake_dnse.source().price_board(["FPT", "VCB", "ACB"])
    ex = exc_info.value
    assert (ex.done, ex.total) == (1, 3)
    assert ex.df["symbol"].tolist() == ["FPT"]


def test_empty_board_still_has_the_table_columns(fake_dnse):
    df = fake_dnse.source().price_board([])
    assert df.empty
    assert list(df.columns) == _columns(STOCK_PRICE_BOARD_TABLE)


# --------------------------------------------------------------------- candles
def test_daily_bars_land_on_the_vietnam_calendar_day(fake_dnse):
    fake_dnse.ohlc[("FPT", "1D")] = {
        "t": [MON_00Z, TUE_02Z],
        "o": [100.0, 101.0],
        "h": [102.0, 103.0],
        "l": [99.0, 100.0],
        "c": [101.0, 102.5],
        "v": [1000, 2000],
    }
    df = fake_dnse.source().ohlcv(["FPT"], intervals=(OHLCVInterval.D1,))

    assert list(df.columns) == _columns(STOCK_OHLCV_TABLE)
    # 00:00Z and 02:00Z are both mid-morning in Vietnam → that day, at midnight.
    assert df["time"].tolist() == [datetime(2026, 7, 20), datetime(2026, 7, 21)]
    # event_dt is the UTC instant of that VN midnight (UTC+7).
    assert df["event_dt"].tolist() == [
        datetime(2026, 7, 19, 17, 0),
        datetime(2026, 7, 20, 17, 0),
    ]
    assert df["close"].tolist() == [Decimal("101000"), Decimal("102500")]
    # Candle volume is already in shares — not scaled.
    assert df["volume"].tolist() == [1000, 2000]
    assert set(df["interval"]) == {"1D"}
    assert set(df["source"]) == {"DNSE"}


def test_two_stamps_for_one_day_collapse_to_one_bar(fake_dnse):
    """The PK is (symbol, time, interval): a duplicate would fail the upsert."""
    fake_dnse.ohlc[("FPT", "1D")] = {
        "t": [MON_00Z, MON_00Z + 7200],
        "o": [1, 1],
        "h": [1, 1],
        "l": [1, 1],
        "c": [1.0, 2.0],
        "v": [1, 2],
    }
    df = fake_dnse.source().ohlcv(["FPT"], intervals=(OHLCVInterval.D1,))
    assert len(df) == 1
    assert df.iloc[0]["close"] == Decimal("2000")  # the later stamp wins


def test_intraday_bars_keep_their_wall_clock(fake_dnse):
    fake_dnse.ohlc[("FPT", "1h")] = {
        "t": [MON_00Z + 2 * 3600],  # 02:00Z = 09:00 in Vietnam
        "o": [1],
        "h": [1],
        "l": [1],
        "c": [1],
        "v": [1],
    }
    df = fake_dnse.source().ohlcv(["FPT"], intervals=(OHLCVInterval.H1,))
    assert df["time"].tolist() == [datetime(2026, 7, 20, 9, 0)]
    assert df["event_dt"].tolist() == [datetime(2026, 7, 20, 2, 0)]


def test_default_crawl_asks_for_daily_and_weekly_over_the_lookback(fake_dnse):
    fake_dnse.source().ohlcv(["FPT"])
    ohlc_calls = [c for c in fake_dnse.calls if c == "/price/ohlc"]
    assert len(ohlc_calls) == 2  # 1D + 1W, one page each


def test_explicit_window_is_sent_as_unix_seconds(fake_dnse):
    seen: list = []
    source = fake_dnse.source()
    original = source.client.ohlc

    def spy(symbol, **kw):
        seen.append(kw)
        return original(symbol, **kw)

    source.client.ohlc = spy
    source.ohlcv(
        ["FPT"],
        intervals=(OHLCVInterval.D1,),
        start=datetime(2026, 7, 20, tzinfo=UTC),
        end=datetime(2026, 7, 21, tzinfo=UTC),
    )
    assert seen == [{"resolution": "1D", "start": MON_00Z, "end": MON_00Z + 86400}]


# --------------------------------------------------------------------- catalog
def test_catalog_keeps_listed_shares_and_etfs_with_index_tags(fake_dnse):
    fake_dnse.instruments["ST"] = [
        {
            "symbol": "FPT",
            "marketId": "STO",
            "securityGroupId": "ST",
            "name": "CTCP FPT",
            "indexName": ["VN100", "VN30", "VNIT"],
            "listedDate": "2006-12-13",
        },
        {
            "symbol": "shs",
            "marketId": "STX",
            "securityGroupId": "ST",
            "shortName": "SHS",
        },
        # Derivatives board — not something a watchlist holds.
        {"symbol": "VN30F1M", "marketId": "DVX", "securityGroupId": "ST"},
    ]
    fake_dnse.instruments["EF"] = [
        {"symbol": "E1VFVN30", "marketId": "STO", "securityGroupId": "EF"}
    ]
    entries = {e["code"]: e for e in fake_dnse.source().catalog()}

    assert set(entries) == {"FPT", "SHS", "E1VFVN30"}
    # Only the baseline indices become tags, in a stable order.
    assert entries["FPT"]["tags"] == ["VN30", "VN100"]
    assert entries["FPT"]["meta_json"]["indices"] == ["VN100", "VN30", "VNIT"]
    assert entries["FPT"]["meta_json"]["exchange"] == "HOSE"
    # Falls back to the short name; the symbol is upper-cased.
    assert entries["SHS"]["name"] == "SHS"
    assert entries["SHS"]["meta_json"]["exchange"] == "HNX"
    assert entries["E1VFVN30"]["tags"] == []


def test_listing_frame_matches_the_table():
    df = DnseStockSource.listing_frame([{"code": "FPT", "name": "CTCP FPT"}])
    assert list(df.columns) == _columns(STOCK_LISTING_TABLE)
    assert df.iloc[0][["symbol", "organ_name", "source"]].tolist() == [
        "FPT",
        "CTCP FPT",
        "DNSE",
    ]


# ---------------------------------------------------------------------- tables
def test_ohlcv_primary_key():
    assert set(STOCK_OHLCV_TABLE.get_primary_key_columns()) == {
        "symbol",
        "time",
        "interval",
    }


def test_listing_primary_key():
    assert STOCK_LISTING_TABLE.get_primary_key_columns() == ["symbol"]
