"""Wire models for the DNSE market-data responses Kactus reads.

These describe a third party's payload, not Kactus's API, so they keep DNSE's
units verbatim (prices in **thousands of VND**, see :mod:`.const`) and are
never served to a client. Prices are ``Decimal`` end to end: the client parses
JSON floats straight into ``Decimal``, so scaling to VND loses nothing.
"""

from __future__ import annotations

from decimal import Decimal

from kactus_common.schemas import BaseSchema
from pydantic import ConfigDict, Field


class _DnseModel(BaseSchema):
    model_config = ConfigDict(populate_by_name=True)


class DnseOhlc(_DnseModel):
    """Column arrays, TradingView style — index ``i`` across them is one bar.

    ``time`` is unix seconds (UTC). ``next_time`` non-zero means the server
    truncated the window; the client follows it before returning.
    """

    time: list[int] = Field(default_factory=list, alias="t")
    open: list[Decimal | None] = Field(default_factory=list, alias="o")
    high: list[Decimal | None] = Field(default_factory=list, alias="h")
    low: list[Decimal | None] = Field(default_factory=list, alias="l")
    close: list[Decimal | None] = Field(default_factory=list, alias="c")
    volume: list[float | None] = Field(default_factory=list, alias="v")
    next_time: int = Field(0, alias="nextTime")


class DnseInstrument(_DnseModel):
    """One row of ``/market/instruments``."""

    symbol: str
    market_id: str | None = Field(None, alias="marketId")
    security_group_id: str | None = Field(None, alias="securityGroupId")
    symbol_type: str | None = Field(None, alias="symbolType")
    listed_date: str | None = Field(None, alias="listedDate")
    short_name: str | None = Field(None, alias="shortName")
    name: str | None = None
    index_name: list[str] | None = Field(None, alias="indexName")


class DnseSecdef(_DnseModel):
    """Reference / ceiling / floor for the session (``/price/{s}/secdef``)."""

    symbol: str
    market_id: str | None = Field(None, alias="marketId")
    board_id: str | None = Field(None, alias="boardId")
    basic_price: Decimal | None = Field(None, alias="basicPrice")
    ceiling_price: Decimal | None = Field(None, alias="ceilingPrice")
    floor_price: Decimal | None = Field(None, alias="floorPrice")
    security_status: str | None = Field(None, alias="securityStatus")
    #: Vietnam wall-clock without an offset (docs/dnse/02 §5).
    time: str | None = None


class DnseTrade(_DnseModel):
    """Latest match (``/price/{s}/trades/latest``)."""

    symbol: str
    match_price: Decimal | None = Field(None, alias="matchPrice")
    match_qtty: float | None = Field(None, alias="matchQtty")
    side: str | None = None
    avg_price: Decimal | None = Field(None, alias="avgPrice")
    #: Lots of :data:`~kactus_stock_vn.dnse.const.TRADE_VOLUME_LOT` shares.
    total_volume_traded: float | None = Field(None, alias="totalVolumeTraded")
    gross_trade_amount: Decimal | None = Field(None, alias="grossTradeAmount")
    highest_price: Decimal | None = Field(None, alias="highestPrice")
    lowest_price: Decimal | None = Field(None, alias="lowestPrice")
    open_price: Decimal | None = Field(None, alias="openPrice")
    #: Vietnam wall-clock without an offset (docs/dnse/02 §5).
    time: str | None = None
