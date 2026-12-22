"""kactus-data internal exceptions."""

from __future__ import annotations

import pandas as pd


class RateLimitedError(Exception):
    """Upstream rate limit or daily quota hit mid-crawl.

    Raised by the fetch layer (``DnseStockSource``) on DNSE's 429 / 403
    "Quota exceeded": every remaining code would fail the same way, so the loop
    stops early.

    Carries the partial result: on the fetch side ``df`` holds the rows
    collected before the limit hit; the provider stores them, then re-raises
    with ``rows_stored`` set (and ``df`` dropped) so the job layer can finish
    FAILED with a full reason while keeping the data.
    """

    def __init__(
        self,
        *,
        done: int,
        total: int,
        rows_stored: int = 0,
        df: pd.DataFrame | None = None,
    ) -> None:
        self.done = done
        self.total = total
        self.rows_stored = rows_stored
        self.df = df
        super().__init__(f"rate limited after {done}/{total} codes")
