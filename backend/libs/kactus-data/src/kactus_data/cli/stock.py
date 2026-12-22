"""CLI commands for stock price data collection (DNSE OpenAPI V2).

Writes DuckDB directly, so run it where no data plane holds the file::

    python manage.py data stock ohlcv -s FPT,VCB --start 2024-01-01 --end 2024-12-31
    python manage.py data stock ohlcv -s FPT -i 1H
    python manage.py data stock listing

Needs ``KACTUS_DNSE_API_KEY`` / ``KACTUS_DNSE_API_SECRET``.
"""

from __future__ import annotations

from datetime import date, datetime, time

import typer
from kactus_common.datetimes import VN_TZ
from kactus_data.config import DataSettings
from kactus_data.exceptions import RateLimitedError
from kactus_data.sources.stock.dnse import DnseStockSource, build_dnse_client
from kactus_data.sources.stock.tables import STOCK_LISTING_TABLE, STOCK_OHLCV_TABLE
from kactus_data.storage.duckdb import DuckDBStorage
from kactus_stock_vn.const import OHLCVInterval
from kactus_stock_vn.dnse import DnseError
from typer import Context, Option, Typer

cli = Typer()

_defaults = DataSettings()


def _vn_bound(day: str | None, edge: time) -> datetime | None:
    """A Vietnam calendar day → the aware instant at its start or end."""
    if not day:
        return None
    return datetime.combine(date.fromisoformat(day), edge, tzinfo=VN_TZ)


@cli.callback()
def main(
    ctx: Context,
    db_path: str = Option(_defaults.db_path, help="Path to DuckDB database file"),
):
    """Stock price data collection commands."""
    ctx.obj = {
        "storage": DuckDBStorage(db_path),
        "source": DnseStockSource(build_dnse_client(_defaults)),
    }


@cli.command()
def ohlcv(
    ctx: Context,
    symbols: str = Option(
        ..., "--symbol", "-s", help="Symbol(s), comma-separated (e.g. FPT,VCB)"
    ),
    start: str | None = Option(
        None, "--start", help="Start day, YYYY-MM-DD (default: the crawl lookback)"
    ),
    end: str | None = Option(None, "--end", help="End day, YYYY-MM-DD (default: now)"),
    interval: OHLCVInterval = Option(
        OHLCVInterval.D1, "--interval", "-i", help="Candle interval"
    ),
):
    """Fetch OHLCV candles from DNSE and upsert them into DuckDB."""
    codes = [c.strip().upper() for c in symbols.split(",") if c.strip()]
    storage: DuckDBStorage = ctx.obj["storage"]
    source: DnseStockSource = ctx.obj["source"]
    typer.echo(f"Fetching OHLCV {interval} for {', '.join(codes)} from DNSE ...")
    try:
        df = source.ohlcv(
            codes,
            intervals=(interval,),
            start=_vn_bound(start, time.min),
            end=_vn_bound(end, time.max),
        )
    except RateLimitedError as ex:
        stored = storage.store(STOCK_OHLCV_TABLE, ex.df) if ex.df is not None else 0
        typer.secho(f"✗ {ex} — stored {stored} partial rows", fg=typer.colors.RED)
        raise typer.Exit(1) from ex
    except DnseError as ex:
        typer.secho(f"✗ {ex}", fg=typer.colors.RED)
        raise typer.Exit(1) from ex
    stored = storage.store(STOCK_OHLCV_TABLE, df)
    typer.secho(f"✓ Stored {stored} candles", fg=typer.colors.GREEN)


@cli.command()
def listing(ctx: Context):
    """Refresh ``stock_listing`` from DNSE's instrument catalog (shares + ETFs).

    The Postgres catalog (``supported_assets``) is ``portfolio sync-catalog``.
    """
    storage: DuckDBStorage = ctx.obj["storage"]
    source: DnseStockSource = ctx.obj["source"]
    typer.echo("Fetching the listed-instrument catalog from DNSE ...")
    try:
        entries = source.catalog()
    except DnseError as ex:
        typer.secho(f"✗ {ex}", fg=typer.colors.RED)
        raise typer.Exit(1) from ex
    stored = storage.store(STOCK_LISTING_TABLE, source.listing_frame(entries))
    typer.secho(f"✓ Stored {stored} symbols", fg=typer.colors.GREEN)
