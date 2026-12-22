"""Every DuckDB table this package owns, in one place.

The OLAP side has no Alembic equivalent — tables are created lazily with
``CREATE TABLE IF NOT EXISTS`` on first write. This registry is what lets the
``schema`` CLI diff a live database against the current definitions and
rebuild the ones that have drifted.

Add new tables here as they are defined, or they will be invisible to the
drift check. Tables dropped from the code (the vnstock-era ``stock_company``,
``stock_finance``, ``stock_news`` …) are simply no longer listed: an existing
database keeps them, unread and unwritten.

Timezone convention: ``event_dt`` is a reserved column name — on every table
that has it, it is the canonical UTC instant (naive UTC wall-clock) derived from
that row's native timestamp, and the single axis all time filtering / sync
compares against. Every other datetime/date column holds the source value
verbatim (Vietnam local, or a calendar day). See ``kactus_common.datetimes`` and
``kactus_data.util.time``.
"""

from kactus_common.database.duckdb.schema import Table
from kactus_data.sources.gold.history_tables import GOLD_PRICE_HISTORY_TABLE
from kactus_data.sources.gold.portfolio_tables import (
    GOLD_PRICE_BOARD_TABLE,
    GOLD_PRICE_TICK_TABLE,
)
from kactus_data.sources.stock.portfolio_tables import STOCK_PRICE_BOARD_TABLE
from kactus_data.sources.stock.tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE

ALL_TABLES: list[Table] = [
    GOLD_PRICE_BOARD_TABLE,
    GOLD_PRICE_HISTORY_TABLE,
    GOLD_PRICE_TICK_TABLE,
    STOCK_LISTING_TABLE,
    STOCK_OHLCV_TABLE,
    STOCK_PRICE_BOARD_TABLE,
]

TABLES_BY_NAME: dict[str, Table] = {t.name: t for t in ALL_TABLES}

__all__ = ["ALL_TABLES", "TABLES_BY_NAME"]
