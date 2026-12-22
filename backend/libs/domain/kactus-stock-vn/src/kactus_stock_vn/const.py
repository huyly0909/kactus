"""Stock API constants — the half of the contract both planes need.

Values mirror what the ETL writes into DuckDB, so the API rejects anything that
could never match a stored row instead of silently returning an empty list.

The DuckDB *table names* deliberately do NOT live here — they are a detail of
how the data plane stores rows, not of the wire contract, and belong with the
SQL in ``kactus_data.market.const``. The generic OLAP read cap (``MAX_LIMIT``)
is infrastructure and stays in ``kactus_common.database.duckdb.consts``.
"""

from __future__ import annotations

from enum import StrEnum

# Per-endpoint default read limits.
DEFAULT_OHLCV_LIMIT = 500
DEFAULT_LIST_LIMIT = 50


class OHLCVInterval(StrEnum):
    """Candle intervals DNSE serves (``kactus_stock_vn.dnse.const.RESOLUTION``).

    No monthly bar: DNSE does not publish one. The scheduled crawl stores
    :data:`CRAWLED_INTERVALS`; the rest are reachable through the CLI.
    """

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1H"
    D1 = "1D"
    W1 = "1W"


#: What the daily OHLCV crawl stores — exactly the intervals the chart offers.
CRAWLED_INTERVALS: tuple[OHLCVInterval, ...] = (OHLCVInterval.D1, OHLCVInterval.W1)
