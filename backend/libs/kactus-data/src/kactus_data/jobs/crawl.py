"""Blocking crawl primitives shared by the queue handlers and the CLI.

Crawl *tracking* lives in the sync queue (see :mod:`crawl_handlers`); this
module holds the pieces that actually do work: the SystemExit-safe thread
wrapper, the SSE nudge and the catalog refresh. ``CrawlRun`` is retired — the
queue rows are the audit trail now.
"""

from __future__ import annotations

import asyncio

from kactus_common.database.oltp.session import DatabaseSessionManager
from kactus_common.portfolio.const import AssetType
from kactus_common.portfolio.events import MarketDataRefreshedPayload
from kactus_common.portfolio.service import SupportedAssetService
from kactus_data.portfolio.provider import AssetProvider
from loguru import logger


async def guarded_to_thread(fn, /, *args):
    """``asyncio.to_thread``, but ``SystemExit`` becomes ``RuntimeError``.

    ``SystemExit`` is a ``BaseException``: it sails past every
    ``except Exception`` and, raised in a worker thread, kills the event loop
    (a third-party ``sys.exit()`` — vnai's rate-limit guard — once took the
    whole data plane down).  Converted inside the thread, it is just a failed
    job. Kept after vnstock's removal as cheap defence against the next
    library that thinks exiting the process is error handling.
    """

    def _guard():
        try:
            return fn(*args)
        except SystemExit as exc:
            raise RuntimeError(f"crawl aborted by sys.exit: {exc}") from exc

    return await asyncio.to_thread(_guard)


async def _emit_refreshed(
    *, asset_type: str, kind: str, codes: list[str], crawl_run_id: int | None = None
) -> None:
    """Foreground (blinker) dispatch — crawls run outside a request.

    ``background=True`` would route through fastapi-events, which is a no-op
    outside a request context.  A missing handler raises ``KeyError`` in blinker
    (e.g. standalone CLI with no SSE wired) — that is benign, not a failure.
    """
    payload = MarketDataRefreshedPayload(
        asset_type=asset_type, kind=kind, codes=codes, crawl_run_id=crawl_run_id
    )
    try:
        await payload.dispatch(background=False)
    except KeyError:
        logger.debug("No SSE handler registered — skipping data_refreshed dispatch")
    except Exception as ex:  # pragma: no cover - defensive
        logger.warning(f"data_refreshed dispatch failed: {ex}")


async def sync_catalog(
    *,
    db: DatabaseSessionManager,
    providers: dict[AssetType, AssetProvider],
    asset_types: list[AssetType] | None = None,
) -> dict[str, int]:
    """Refresh the supported-asset catalog for each (selected) provider.

    One provider failing (e.g. no DNSE key) does not stop the others; the
    failures are re-raised together at the end so the job still ends FAILED
    with every reason.
    """
    out: dict[str, int] = {}
    errors: list[str] = []
    for asset_type, provider in providers.items():
        if asset_types and asset_type not in asset_types:
            continue
        try:
            entries = await guarded_to_thread(provider.fetch_catalog)
        except Exception as ex:
            logger.warning(f"Catalog sync {asset_type} failed: {ex}")
            errors.append(f"{asset_type}: {ex}")
            continue
        async with db.get_session() as session:
            written = await SupportedAssetService.upsert_many(
                session, asset_type=asset_type, entries=entries
            )
        out[str(asset_type)] = written
        logger.info(f"Catalog sync {asset_type}: {written} entries")
    if errors:
        raise RuntimeError("catalog sync failed — " + "; ".join(errors))
    return out
