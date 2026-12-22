"""DNSE errors — split by what the caller should do next.

* :class:`DnseNotConfiguredError` — no key/secret; nothing will work, stop.
* :class:`DnseAuthError` — signature or key rejected; nothing will work, stop.
* :class:`DnseRateLimitError` — hourly rate (429) or daily quota (403) spent;
  every remaining call would fail the same way, so stop and keep what you have.
* :class:`DnseError` — anything else (one symbol's 4xx/5xx, a network blip);
  skip that call and carry on.
"""

from __future__ import annotations


class DnseError(Exception):
    """A DNSE request failed."""

    def __init__(
        self, message: str, *, status: int | None = None, code: str | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class DnseNotConfiguredError(DnseError):
    """No API key/secret — OpenAPI V2 has no anonymous market-data route."""


class DnseAuthError(DnseError):
    """The key, the signature or the ``Date`` skew (±1 min) was rejected."""


class DnseRateLimitError(DnseError):
    """Per-endpoint hourly rate (HTTP 429) or daily quota (HTTP 403) exceeded."""
