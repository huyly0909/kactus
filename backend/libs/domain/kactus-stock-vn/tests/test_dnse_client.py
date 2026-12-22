"""DNSE OpenAPI client — signing, paging and error mapping over a mock transport."""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import unquote

import httpx
import pytest
from kactus_stock_vn.dnse import (
    DnseAuthError,
    DnseClient,
    DnseError,
    DnseNotConfiguredError,
    DnseRateLimitError,
)
from kactus_stock_vn.dnse.auth import http_date, signature_headers

NOW = datetime(2026, 10, 14, 5, 0, 0, tzinfo=UTC)
NONCE = "c9a8f88b472c9721fde161e0d89df8cc"


def _client(handler, **kwargs) -> DnseClient:
    return DnseClient(
        kwargs.pop("api_key", "key"),
        kwargs.pop("api_secret", "secret"),
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        nonce=lambda: NONCE,
        **kwargs,
    )


# ------------------------------------------------------------------- signing
def test_http_date_is_rfc1123_with_numeric_offset():
    assert http_date(NOW) == "Wed, 14 Oct 2026 05:00:00 +0000"


def test_signature_matches_reference_hmac():
    date = http_date(NOW)
    headers = signature_headers(
        "GET", "/price/ohlc", api_key="key", api_secret="secret", date=date, nonce=NONCE
    )
    message = f"(request-target): get /price/ohlc\ndate: {date}\nnonce: {NONCE}"
    expected = base64.b64encode(
        hmac.new(b"secret", message.encode(), hashlib.sha256).digest()
    ).decode()

    sig_header = headers["X-Signature"]
    signature = sig_header.split('signature="')[1].split('"')[0]
    assert unquote(signature) == expected
    # Percent-encoded: no raw base64 specials reach the header.
    assert not set("+/=") & set(signature)
    assert headers["X-API-Key"] == "key"
    assert headers["Date"] == date
    assert f'nonce="{NONCE}"' in sig_header


def test_request_is_signed_over_path_without_query():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"t": [], "nextTime": 0})

    _client(handler).ohlc("FPT", resolution="1D", start=0, end=10)

    request = seen[0]
    expected = signature_headers(
        "GET",
        "/price/ohlc",
        api_key="key",
        api_secret="secret",
        date=http_date(NOW),
        nonce=NONCE,
    )
    assert request.headers["X-Signature"] == expected["X-Signature"]
    assert request.headers["version"] == "2026-07-23"
    assert request.url.params["symbol"] == "FPT"
    assert request.url.params["resolution"] == "1D"


def test_unconfigured_client_raises_before_any_request():
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("must not be called")

    client = _client(handler, api_key="", api_secret="")
    assert client.configured is False
    with pytest.raises(DnseNotConfiguredError):
        client.secdef("FPT")


# -------------------------------------------------------------------- paging
def test_ohlc_follows_next_time_and_keeps_decimals():
    pages = {
        0: {
            "t": [1, 2],
            "o": [57.1, 57.2],
            "h": [58, 58],
            "l": [56, 56],
            "c": [57.5, 57.6],
            "v": [100, 200],
            "nextTime": 3,
        },
        3: {
            "t": [3],
            "o": [57.3],
            "h": [58],
            "l": [56],
            "c": [57.7],
            "v": [300],
            "nextTime": 0,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pages[int(request.url.params["from"])])

    bars = _client(handler).ohlc("FPT", resolution="1D", start=0, end=10)
    assert bars.time == [1, 2, 3]
    assert bars.open[0] == Decimal("57.1")
    assert isinstance(bars.close[2], Decimal)
    assert bars.volume == [100, 200, 300]


def test_ohlc_stops_on_a_cursor_that_does_not_advance():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "t": [5],
                "o": [1],
                "h": [1],
                "l": [1],
                "c": [1],
                "v": [1],
                "nextTime": 5,
            },
        )

    _client(handler).ohlc("FPT", resolution="1D", start=5, end=10)
    assert calls == 1


def test_instruments_pages_until_total():
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        assert request.url.params["securityGroupId"] == "ST"
        rows = [
            {"symbol": f"S{page}{i}", "marketId": "STO", "indexName": ["VN30"]}
            for i in range(2)
        ]
        return httpx.Response(
            200, json={"data": rows, "total": 3, "page": page, "pageSize": 2}
        )

    out = _client(handler).instruments(security_group_id="ST", page_size=2)
    # 2 + 2 ≥ total 3 → stop after the second page.
    assert [i.symbol for i in out] == ["S10", "S11", "S20", "S21"]
    assert out[0].market_id == "STO"
    assert out[0].index_name == ["VN30"]


def test_secdef_and_latest_trade_prefer_main_board():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/secdef"):
            return httpx.Response(
                200,
                json=[
                    {"symbol": "FPT", "boardId": "G4", "basicPrice": 1},
                    {
                        "symbol": "FPT",
                        "boardId": "G1",
                        "basicPrice": 57.1,
                        "ceilingPrice": 61.0,
                        "floorPrice": 53.2,
                    },
                ],
            )
        return httpx.Response(
            200,
            json={
                "trades": [
                    {
                        "symbol": "FPT",
                        "boardId": "G1",
                        "matchPrice": 57.5,
                        "totalVolumeTraded": 395950,
                    },
                ]
            },
        )

    client = _client(handler)
    secdef = client.secdef("FPT")
    trade = client.latest_trade("FPT")
    assert secdef is not None and secdef.basic_price == Decimal("57.1")
    assert secdef.ceiling_price == Decimal("61.0")
    assert trade is not None and trade.match_price == Decimal("57.5")
    assert trade.total_volume_traded == 395950


def test_latest_trade_is_none_before_first_match():
    client = _client(lambda request: httpx.Response(200, json={"trades": []}))
    assert client.latest_trade("FPT") is None


# -------------------------------------------------------------------- errors
@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (429, {"message": "Too many requests"}, DnseRateLimitError),
        (403, {"code": "OA-401", "message": "Quota exceeded"}, DnseRateLimitError),
        (401, {"message": "Invalid signature"}, DnseAuthError),
        (403, {"message": "Forbidden"}, DnseAuthError),
        (500, {"message": "boom"}, DnseError),
    ],
)
def test_error_mapping(status, body, expected):
    client = _client(lambda request: httpx.Response(status, json=body))
    with pytest.raises(expected) as info:
        client.secdef("FPT")
    assert type(info.value) is expected
    assert info.value.status == status


def test_transport_failure_becomes_dnse_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(DnseError, match="request failed"):
        _client(handler).secdef("FPT")
