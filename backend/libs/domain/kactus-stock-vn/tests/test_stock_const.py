"""Tests for the stock domain contract (wire values must not drift)."""

from __future__ import annotations

from decimal import Decimal

from kactus_stock_vn.const import CRAWLED_INTERVALS, OHLCVInterval
from kactus_stock_vn.dnse.const import RESOLUTION
from kactus_stock_vn.schema import StockDetailSchema, StockQuoteSchema


def test_interval_wire_values_unchanged():
    """Stored ``stock_ohlcv.interval`` values must survive the vendor switch."""
    assert OHLCVInterval.D1 == "1D"
    assert OHLCVInterval.W1 == "1W"
    assert OHLCVInterval.H1 == "1H"


def test_every_interval_maps_to_a_dnse_resolution():
    """An interval DNSE cannot serve must not be offered to the API."""
    assert set(RESOLUTION) == set(OHLCVInterval)
    assert set(CRAWLED_INTERVALS) <= set(OHLCVInterval)


def test_quote_schema_serialises_money_as_string():
    quote = StockQuoteSchema(symbol="FPT", match_price=Decimal("57100"), ref_price=None)
    dumped = quote.model_dump(mode="json")
    assert dumped["match_price"] == "57100"
    detail = StockDetailSchema(symbol="FPT", organ_name="FPT Corp", quote=quote)
    assert detail.quote is not None and detail.quote.symbol == "FPT"
