"""Shared fixtures for kactus-data: an in-memory DNSE behind ``MockTransport``.

The stock source is exercised through a real :class:`DnseClient` — signing,
paging, JSON → ``Decimal`` parsing and error mapping all run — with only the
network replaced. Payloads are in DNSE's own units (thousands of VND, volume
in lots), so a test that reads ``10`` back as ``10000`` is checking the
scaling, not restating the fixture.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest
from kactus_data.sources.stock.dnse import DnseStockSource
from kactus_stock_vn.dnse import DnseClient

Handler = Callable[[httpx.Request], httpx.Response]


class FakeDnse:
    """Answers DNSE's four market-data routes from per-symbol tables.

    * ``secdef`` / ``trades`` — symbol → payload; a missing symbol falls back
      to :attr:`default_secdef` / :attr:`default_trade`, ``None`` means "no
      board" (empty list) for that symbol.
    * ``ohlc`` — ``(symbol, resolution)`` → ``{"t": …, "o": …}`` body.
    * ``instruments`` — security group → rows.
    * ``fail`` — symbol → HTTP status; every route for that symbol errors.
    """

    def __init__(self) -> None:
        self.default_secdef: dict | None = {
            "basicPrice": 9.5,
            "ceilingPrice": 10.15,
            "floorPrice": 8.85,
        }
        self.default_trade: dict | None = {"matchPrice": 10.0, "totalVolumeTraded": 100}
        self.secdef: dict[str, dict | None] = {}
        self.trades: dict[str, dict | None] = {}
        self.ohlc: dict[tuple[str, str], dict] = {}
        self.instruments: dict[str, list[dict]] = {}
        self.fail: dict[str, int] = {}
        self.calls: list[str] = []

    # ------------------------------------------------------------- routing
    def __call__(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        params = request.url.params
        self.calls.append(request.url.path)

        if parts == ["market", "instruments"]:
            rows = self.instruments.get(params.get("securityGroupId", ""), [])
            return httpx.Response(200, json={"data": rows, "total": len(rows)})

        symbol = params.get("symbol") if parts == ["price", "ohlc"] else parts[1]
        if symbol in self.fail:
            status = self.fail[symbol]
            message = "Quota exceeded" if status == 403 else f"error {status}"
            return httpx.Response(status, json={"message": message})

        if parts == ["price", "ohlc"]:
            body = self.ohlc.get((symbol, params.get("resolution", "")), {"t": []})
            return httpx.Response(200, json={"nextTime": 0, **body})
        if parts[-1] == "secdef":
            row = self.secdef.get(symbol, self.default_secdef)
            rows = [] if row is None else [{"symbol": symbol, "boardId": "G1", **row}]
            return httpx.Response(200, json=rows)
        if parts[-2:] == ["trades", "latest"]:
            row = self.trades.get(symbol, self.default_trade)
            rows = [] if row is None else [{"symbol": symbol, "boardId": "G1", **row}]
            return httpx.Response(200, json={"trades": rows})
        return httpx.Response(404, json={"message": "not found"})

    # ------------------------------------------------------------ builders
    def client(self, *, api_key: str = "key", api_secret: str = "secret") -> DnseClient:
        return DnseClient(
            api_key, api_secret, transport=httpx.MockTransport(self), clock=_now
        )

    def source(self, **kwargs) -> DnseStockSource:
        return DnseStockSource(self.client(**kwargs), clock=_now)


#: A fixed "now" — inside the session on a weekday, so nothing date-dependent
#: drifts with the calendar the suite happens to run on.
NOW = datetime(2026, 7, 22, 8, 0, tzinfo=UTC)


def _now() -> datetime:
    return NOW


@pytest.fixture
def fake_dnse() -> FakeDnse:
    return FakeDnse()
