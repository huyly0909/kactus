"""kactus-stock-vn — the Vietnam stock-market domain (enums, schemas, DNSE).

A **domain lib**, not infrastructure: candle intervals, what a quote row looks
like and how to talk to the exchange-data vendor are stock-market business
content, which is why they do not sit in kactus-common (``CLAUDE.md``:
kactus-common is infrastructure only). Like ``kactus_gold``, it lives in
``libs/domain/`` below the libs layer: kactus-fin (market forwarder) may not
import kactus-data, and kactus-data (ETL) needs the same contracts — the shared
shapes live here so neither can drift.

* ``const``  — candle intervals + per-endpoint default read limits.
* ``schema`` — market read models (listing, quote, candle), built by the data
  plane and re-parsed by the control plane.
* ``dnse``   — the DNSE OpenAPI V2 client (signed REST, prices + catalog).
  Only the data plane calls it; kactus-fin never crawls.

No ORM models; the stock tables are OLAP (DuckDB), defined in kactus-data.
"""

# ORM model modules in this package — used by load_models() for Alembic autogenerate
MODELS: list[str] = []
