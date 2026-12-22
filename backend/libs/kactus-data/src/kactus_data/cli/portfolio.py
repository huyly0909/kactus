"""Portfolio crawl & catalog CLI (ops / manual triggers).

Examples::

    python manage.py data portfolio sync-catalog --asset-type stock
    python manage.py data portfolio crawl --kind quotes --codes FPT,VCB
"""

from __future__ import annotations

import asyncio

import typer
from kactus_common.cli import AsyncTyper
from kactus_common.database.oltp.session import get_db
from kactus_common.portfolio.const import AssetType, CrawlKind
from kactus_data.config import get_settings
from kactus_data.jobs.crawl import sync_catalog
from kactus_data.portfolio.provider import build_providers
from kactus_data.sources.stock.dnse import build_dnse_client
from kactus_data.storage.duckdb import DuckDBStorage

cli = AsyncTyper(help="Portfolio crawl & catalog operations")


def _bootstrap():
    """Register settings, build storage + providers (DNSE key from settings)."""
    settings = get_settings()
    storage = DuckDBStorage(settings.db_path)
    providers = build_providers(
        storage,
        dnse=build_dnse_client(settings),
        mihong_token=settings.mihong_xsrf_token,
    )
    return get_db(), providers


@cli.command("sync-catalog")
def sync_catalog_cmd(
    asset_type: str = typer.Option("stock", "--asset-type", "-a", help="stock | gold"),
):
    """Refresh the supported-asset catalog for an asset type."""
    db, providers = _bootstrap()
    at = AssetType(asset_type.upper())
    out = asyncio.run(sync_catalog(db=db, providers=providers, asset_types=[at]))
    typer.secho(f"✓ Catalog synced: {out}", fg=typer.colors.GREEN)


@cli.command()
def crawl(
    kind: CrawlKind = typer.Option(
        CrawlKind.QUOTES, "--kind", "-k", help="quotes | ohlcv (ohlcv is stock-only)"
    ),
    codes: str = typer.Option(
        ..., "--codes", "-c", help="Comma-separated codes, e.g. FPT,VCB"
    ),
    asset_type: str = typer.Option("stock", "--asset-type", "-a", help="stock | gold"),
):
    """Crawl a dataset for an explicit set of codes (bypasses the watchlist union).

    Runs the provider inline — no queue, no dispatcher — so it works standalone.
    """
    _, providers = _bootstrap()
    code_list = [c.strip().upper() for c in codes.split(",") if c.strip()]
    if not code_list:
        typer.secho("No codes given", fg=typer.colors.RED)
        raise typer.Exit(1)
    provider = providers.get(AssetType(asset_type.upper()))
    if provider is None or kind not in provider.supported_kinds():
        typer.secho(f"No provider crawls {asset_type}:{kind}", fg=typer.colors.RED)
        raise typer.Exit(1)
    rows = provider.crawl(kind, code_list)
    typer.secho(f"✓ Crawled {rows} rows", fg=typer.colors.GREEN)
