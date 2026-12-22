#!/usr/bin/env python3
"""Import smoke tests — verify all kactus-data modules import correctly."""


class TestCoreImports:
    """Verify core kactus-data modules import."""

    def test_import_package(self):
        import kactus_data

        assert kactus_data is not None

    def test_import_schemas(self):
        from kactus_data.schemas import SyncDataResponse

        assert SyncDataResponse is not None

    def test_import_http_source(self):
        from kactus_data.sources.http import HttpDataSource

        assert HttpDataSource is not None

    def test_import_storage(self):
        from kactus_data.storage.duckdb import DuckDBStorage

        assert DuckDBStorage is not None

    def test_import_pipeline(self):
        from kactus_data.pipeline import SyncPipeline

        assert SyncPipeline is not None

    def test_import_jobs(self):
        import kactus_data.jobs

        assert kactus_data.jobs is not None

    def test_cross_package_import(self):
        from kactus_common.database.duckdb.client import DatabaseClient

        assert DatabaseClient is not None


class TestGoldImports:
    def test_import_gold_mihong(self):
        from kactus_data.sources.gold.mihong import MihongGoldSource

        assert MihongGoldSource is not None


class TestStockImports:
    def test_import_dnse_source(self):
        from kactus_data.sources.stock.dnse import DnseStockSource

        assert DnseStockSource is not None

    def test_import_stock_package(self):
        from kactus_data.sources.stock import DnseStockSource

        assert DnseStockSource is not None

    def test_vnstock_is_not_installed(self):
        """The SDK left the dependency tree with the migration — keep it out."""
        import importlib.util

        assert importlib.util.find_spec("vnstock") is None
        assert importlib.util.find_spec("vnai") is None


class TestDomainPlaceholders:
    def test_import_coin(self):
        import kactus_data.sources.coin

        assert kactus_data.sources.coin is not None
