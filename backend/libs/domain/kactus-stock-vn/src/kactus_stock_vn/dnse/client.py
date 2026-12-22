"""Synchronous DNSE OpenAPI V2 client — the market-data subset Kactus reads.

Blocking by design: the callers (kactus-data providers) already run on a
worker thread, one crawl at a time. Every request is HMAC-signed
(:mod:`.auth`); there is no anonymous market-data route on V2.

Only four endpoints are wrapped — candles, the instrument catalog, the session
reference prices and the latest match — because those are all a price board
plus a chart need. The rest of the spec (order book, foreign flow, indices,
orders) is deliberately not here until something reads it.

Licensing: DNSE's LightSpeed terms restrict API data to the key holder's own
trading; showing it to other users needs DNSE's written consent
(docs/dnse/01 §2.1). That is an operational precondition, not a code one.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Self
from urllib.parse import quote

import httpx

from .auth import http_date, signature_headers
from .const import (
    API_VERSION,
    DEFAULT_BASE_URL,
    INSTRUMENTS_PAGE_SIZE,
    MAIN_BOARD_ID,
    MAX_PAGES,
)
from .errors import DnseAuthError, DnseError, DnseNotConfiguredError, DnseRateLimitError
from .models import DnseInstrument, DnseOhlc, DnseSecdef, DnseTrade

DEFAULT_TIMEOUT = 15.0


def _error_for(response: httpx.Response) -> DnseError:
    """Map an HTTP error onto the exception that tells the caller what to do."""
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = str(body.get("message") or body.get("error") or response.text[:200])
    code = body.get("code")
    detail = f"DNSE {status}: {message}"
    # Quota first: the daily-quota error reuses the auth code (``OA-401``)
    # under a 403, and it must not read as a bad key.
    if status == 429 or (status == 403 and "quota" in message.lower()):
        return DnseRateLimitError(detail, status=status, code=code)
    if status in (401, 403):
        return DnseAuthError(detail, status=status, code=code)
    return DnseError(detail, status=status, code=code)


def _pick_board(rows: list[dict]) -> dict | None:
    """The main-board row, else the first — odd-lot prints are never the price."""
    if not rows:
        return None
    for row in rows:
        if row.get("boardId") == MAIN_BOARD_ID:
            return row
    return rows[0]


class DnseClient:
    """Signed GETs against DNSE OpenAPI V2.

    Constructing one without a key is allowed (the data plane must still boot
    to serve gold); the first request then raises
    :class:`DnseNotConfiguredError`.
    """

    def __init__(
        self,
        api_key: str = "",
        api_secret: str = "",
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
        nonce: Callable[[], str] | None = None,
    ) -> None:
        self._api_key = api_key
        self._api_secret = api_secret
        self._http = httpx.Client(
            base_url=base_url, timeout=timeout, transport=transport
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._nonce = nonce or (lambda: uuid.uuid4().hex)

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._api_secret)

    @property
    def base_url(self) -> str:
        return str(self._http.base_url)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------- transport
    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.configured:
            raise DnseNotConfiguredError("DNSE API key/secret not configured")
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        request = self._http.build_request("GET", path, params=clean)
        # Signed over the path as it will actually be sent (base-url prefix
        # included, query excluded) — the SDK's ``urlparse(url).path``.
        request.headers.update(
            signature_headers(
                "GET",
                request.url.path,
                api_key=self._api_key,
                api_secret=self._api_secret,
                date=http_date(self._clock()),
                nonce=self._nonce(),
            )
        )
        request.headers["version"] = API_VERSION
        try:
            response = self._http.send(request)
        except httpx.HTTPError as ex:
            raise DnseError(f"DNSE request failed: {ex}") from ex
        if response.status_code >= 400:
            raise _error_for(response)
        # Floats straight to Decimal: prices are money and get scaled ×1000.
        return json.loads(response.text, parse_float=Decimal)

    # ------------------------------------------------------------ endpoints
    def ohlc(
        self,
        symbol: str,
        *,
        resolution: str,
        start: int,
        end: int,
        security_type: str = "STOCK",
    ) -> DnseOhlc:
        """Bars in ``[start, end]`` (unix seconds), following ``nextTime``."""
        merged = DnseOhlc()
        cursor = start
        for _ in range(MAX_PAGES):
            page = DnseOhlc.model_validate(
                self._get(
                    "/price/ohlc",
                    {
                        "symbol": symbol,
                        "type": security_type,
                        "resolution": resolution,
                        "from": cursor,
                        "to": end,
                    },
                )
            )
            merged.time.extend(page.time)
            merged.open.extend(page.open)
            merged.high.extend(page.high)
            merged.low.extend(page.low)
            merged.close.extend(page.close)
            merged.volume.extend(page.volume)
            # A cursor that does not move forward would loop forever.
            if not page.next_time or page.next_time <= cursor:
                break
            cursor = page.next_time
        return merged

    def instruments(
        self,
        *,
        security_group_id: str | None = None,
        market_id: str | None = None,
        index_name: str | None = None,
        page_size: int = INSTRUMENTS_PAGE_SIZE,
    ) -> list[DnseInstrument]:
        """Every instrument matching the filters, across all pages."""
        out: list[DnseInstrument] = []
        for page in range(1, MAX_PAGES + 1):
            body = self._get(
                "/market/instruments",
                {
                    "securityGroupId": security_group_id,
                    "marketId": market_id,
                    "indexName": index_name,
                    "limit": page_size,
                    "page": page,
                },
            )
            rows = (body or {}).get("data") or []
            out.extend(DnseInstrument.model_validate(r) for r in rows)
            total = int((body or {}).get("total") or 0)
            # ``total`` decides; the server may cap ``limit`` below what we
            # asked for, so a short page alone does not mean the end.
            if not rows or (total and len(out) >= total):
                break
            if not total and len(rows) < page_size:
                break
        return out

    def secdef(self, symbol: str) -> DnseSecdef | None:
        """Session reference, ceiling and floor on the main board."""
        body = self._get(
            f"/price/{quote(symbol, safe='')}/secdef", {"boardId": MAIN_BOARD_ID}
        )
        rows = body if isinstance(body, list) else (body or {}).get("data") or []
        row = _pick_board(rows)
        return DnseSecdef.model_validate(row) if row else None

    def latest_trade(self, symbol: str) -> DnseTrade | None:
        """The most recent main-board match, or ``None`` before the first one."""
        body = self._get(
            f"/price/{quote(symbol, safe='')}/trades/latest",
            {"boardId": MAIN_BOARD_ID},
        )
        rows = (body or {}).get("trades") or []
        row = _pick_board(rows)
        return DnseTrade.model_validate(row) if row else None
