"""HMAC-SHA256 request signing for DNSE OpenAPI V2.

Re-implements ``dnse/api/common.py`` of the official SDK
(github.com/dnse-tech/openapi-sdk) rather than depending on it: the SDK pulls
in order/account plumbing Kactus never uses (there is deliberately no
order-execution domain here).

The signing string is three lower-cased lines; the path excludes the query
string, exactly as the SDK computes it with ``urlparse(url).path``::

    (request-target): get /price/ohlc
    date: Tue, 14 Oct 2026 05:00:00 +0000
    nonce: c9a8f88b472c9721fde161e0d89df8cc
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime
from email.utils import format_datetime
from urllib.parse import quote

from .const import DATE_HEADER


def http_date(now: datetime) -> str:
    """RFC 1123 date with a numeric ``+0000`` offset, locale-independent.

    ``strftime("%a")`` follows the process locale; DNSE rejects anything but
    English day/month names.
    """
    return format_datetime(now.astimezone(UTC), usegmt=False)


def signature_headers(
    method: str,
    path: str,
    *,
    api_key: str,
    api_secret: str,
    date: str,
    nonce: str,
) -> dict[str, str]:
    """Auth headers for one request. ``date`` must be within ±1 min of DNSE."""
    message = f"(request-target): {method.lower()} {path}\ndate: {date}\nnonce: {nonce}"
    digest = hmac.new(api_secret.encode(), message.encode(), hashlib.sha256).digest()
    # Base64, then percent-encode only what base64 can emit beyond [A-Za-z0-9]:
    # ``+``, ``/`` and ``=``.
    signature = quote(base64.b64encode(digest).decode(), safe="")
    return {
        "X-API-Key": api_key,
        DATE_HEADER: date,
        "X-Signature": (
            f'Signature keyId="{api_key}",algorithm="hmac-sha256",'
            f'headers="(request-target) date",signature="{signature}",'
            f'nonce="{nonce}"'
        ),
    }
