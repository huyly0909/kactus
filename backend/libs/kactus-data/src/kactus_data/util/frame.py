"""DataFrame shaping for the positional DuckDB insert."""

from __future__ import annotations

import pandas as pd
from kactus_common.database.duckdb.schema import Table


def to_table_df(rows: list[dict], table: Table) -> pd.DataFrame:
    """Build a DataFrame with exactly ``table``'s columns, in order.

    The register-based INSERT in :class:`DatabaseClient` is positional
    (``SELECT *`` over the registered frame), so a missing or reordered column
    would land values in the wrong place rather than fail. Missing keys become
    NULL; extra keys are dropped.
    """
    cols = [c.name for c in table.columns]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df[cols]
