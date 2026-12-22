"""DNSE OpenAPI V2 — the Vietnam stock price feed (candles, board, catalog).

Lives in the domain lib, not in kactus-data, because it is knowledge of the
Vietnam stock market's source rather than of how Kactus stores it: the ETL
(kactus-data) turns these models into DuckDB rows. Research notes, terms of use
and the unofficial endpoints this deliberately does *not* call: ``docs/dnse/``.
"""

from .client import DnseClient
from .errors import DnseAuthError, DnseError, DnseNotConfiguredError, DnseRateLimitError
from .models import DnseInstrument, DnseOhlc, DnseSecdef, DnseTrade

__all__ = [
    "DnseAuthError",
    "DnseClient",
    "DnseError",
    "DnseInstrument",
    "DnseNotConfiguredError",
    "DnseOhlc",
    "DnseRateLimitError",
    "DnseSecdef",
    "DnseTrade",
]
