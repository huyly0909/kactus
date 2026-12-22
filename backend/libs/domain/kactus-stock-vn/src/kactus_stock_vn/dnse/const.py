"""DNSE OpenAPI V2 constants — hosts, units, board ids, resolution mapping.

Everything here is read off the official docs/spec (``docs/dnse/``). The two
unit constants are the ones that silently corrupt data if wrong, so their
evidence is written next to them.
"""

from __future__ import annotations

from decimal import Decimal

from kactus_stock_vn.const import OHLCVInterval

DEFAULT_BASE_URL = "https://openapi.dnse.com.vn"
#: Simulated data, separate key; DNSE only issues one after a production key.
SANDBOX_BASE_URL = "https://sb-openapi.dnse.com.vn"

#: ``version`` header. Market-data payloads are identical across versions —
#: the 2026-07-23 break only touched orders (string ``orderId``, paging).
API_VERSION = "2026-07-23"

#: The guide and the official SDK send ``Date``; the spec YAML says
#: ``X-Aux-Date``. The SDK is what DNSE actually runs against, so it wins.
DATE_HEADER = "Date"

#: Every DNSE price (OHLC, secdef, trades) is in **thousands of VND**. Kactus
#: stores absolute VND, so ``57.1`` from DNSE lands as ``57100``.
PRICE_UNIT_VND = Decimal(1000)

#: ``trades/latest.totalVolumeTraded`` counts lots of 10 shares, not shares.
#: Two independent observations agree: the spec example (ACB 427,980 at avg
#: 23.435 vs ``grossTradeAmount`` 100.3bn VND → 4.28M shares) and the measured
#: price board (FPT 395,950 vs 3,959,500 on the candle feed, docs/dnse/04 §3).
#: ❓ Not yet confirmed against a live key — check it first when one exists.
TRADE_VOLUME_LOT = 10

#: KRX main board (normal lot). Odd-lot (G4) and put-through trades print on
#: other boards and must never stand in for the session price.
MAIN_BOARD_ID = "G1"

#: Spec example's ``pageSize``; the paging loop trusts ``total``, not this.
INSTRUMENTS_PAGE_SIZE = 100

#: Guard for every paging loop — a server that keeps answering "more" must not
#: pin a worker thread forever.
MAX_PAGES = 200

#: ``marketId`` → the exchange name the rest of Kactus (and users) speak.
MARKET_EXCHANGE: dict[str, str] = {
    "STO": "HOSE",
    "STX": "HNX",
    "UPX": "UPCOM",
}

#: ``securityGroupId`` values Kactus lists: ordinary shares and ETFs. Covered
#: warrants, futures and bonds are out of scope for a portfolio watchlist.
LISTED_SECURITY_GROUPS: tuple[str, ...] = ("ST", "EF")

#: Kactus interval → DNSE ``resolution``. DNSE has no monthly bar; the hourly
#: one is lower-case ``1h`` on OpenAPI (the chart-api spells it ``1H``).
RESOLUTION: dict[OHLCVInterval, str] = {
    OHLCVInterval.M1: "1",
    OHLCVInterval.M5: "5",
    OHLCVInterval.M15: "15",
    OHLCVInterval.M30: "30",
    OHLCVInterval.H1: "1h",
    OHLCVInterval.D1: "1D",
    OHLCVInterval.W1: "1W",
}
