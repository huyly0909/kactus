"""Stock price data — DNSE OpenAPI V2 board, candles and listing.

The HTTP client and its wire models live in the domain lib
(``kactus_stock_vn.dnse``); this package maps them onto DuckDB tables.
"""

from kactus_data.sources.stock.dnse import DnseStockSource
from kactus_data.sources.stock.portfolio_tables import STOCK_PRICE_BOARD_TABLE
from kactus_data.sources.stock.tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE

__all__ = [
    "DnseStockSource",
    "STOCK_LISTING_TABLE",
    "STOCK_OHLCV_TABLE",
    "STOCK_PRICE_BOARD_TABLE",
]
