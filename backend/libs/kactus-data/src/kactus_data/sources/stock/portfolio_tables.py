"""DuckDB (OLAP) table definitions for portfolio stock crawls.

The board keeps a small set of *curated* columns for fast display plus a
``raw_json`` catch-all holding the source payload, so a field the UI does not
show yet is still on disk without a migration.

Only the price board is crawled now. The tables the vnstock era wrote
(``stock_news``, ``stock_ratios``, ``stock_events``, ``stock_foreign_trade``,
``stock_daily_snapshot``) are no longer defined: an existing database keeps
them untouched, nothing reads or writes them, and ``DROP TABLE`` by hand is
safe once their history is no longer wanted.
"""

from kactus_common.database.duckdb.consts import DataType, UpdateStrategy
from kactus_common.database.duckdb.schema import Column, Table

# Latest quote snapshot per symbol (watchlist board). UPSERT on symbol → keep
# only the freshest row. Prices are absolute VND.
STOCK_PRICE_BOARD_TABLE = Table(
    name="stock_price_board",
    columns=[
        Column(
            name="symbol",
            data_type=DataType.STRING,
            is_primary_key=True,
            is_nullable=False,
        ),
        Column(name="match_price", data_type=DataType.DECIMAL),
        Column(name="ref_price", data_type=DataType.DECIMAL),
        Column(name="ceiling", data_type=DataType.DECIMAL),
        Column(name="floor", data_type=DataType.DECIMAL),
        # See stock_ohlcv.volume — FLOAT loses whole shares above ~16.7M.
        Column(name="accumulated_volume", data_type=DataType.DOUBLE),
        Column(name="source", data_type=DataType.STRING),
        Column(name="crawled_at", data_type=DataType.TIMESTAMP),
        Column(name="raw_json", data_type=DataType.STRING),
    ],
    update_strategy=UpdateStrategy.UPSERT,
)
