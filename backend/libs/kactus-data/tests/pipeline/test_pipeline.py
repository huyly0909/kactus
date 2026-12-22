#!/usr/bin/env python3
"""Tests for the SyncPipeline core."""

from datetime import date

from kactus_common.database.duckdb.consts import DataType
from kactus_common.database.duckdb.schema import Column, Table
from kactus_data.schemas import SyncDataResponse
from kactus_data.storage.duckdb import DuckDBStorage


class TestSyncPipeline:
    """Tests for SyncPipeline with HttpDataSource."""

    def test_pipeline_success(self, tmp_path):
        from kactus_data.pipeline import SyncPipeline
        from kactus_data.sources.http import HttpDataSource

        class FakeSource(HttpDataSource):
            def sync(self, start_date, end_date, code):
                return SyncDataResponse(
                    success=True,
                    data_source="fake",
                    code=code,
                    start_date=str(start_date),
                    end_date=str(end_date),
                    data=[{"code": "SJC", "price": 72.5}],
                    timestamp="2024-01-01",
                )

            def _format_request_date(self, d, is_end_date=False):
                return ""

            def _get_headers(self):
                return {}

            def _get_cookies(self):
                return {}

        source = FakeSource("http://fake", "fake")
        storage = DuckDBStorage(str(tmp_path / "pipeline.duckdb"))
        table = Table(
            name="gold",
            columns=[
                Column(name="code", data_type=DataType.STRING),
                Column(name="price", data_type=DataType.FLOAT),
            ],
        )
        result = SyncPipeline(source, storage).run(
            table, "SJC", date(2024, 1, 1), date(2024, 1, 31)
        )
        assert result.success is True
        assert result.rows_fetched == 1
        storage.close()

    def test_pipeline_source_failure(self, tmp_path):
        from kactus_data.pipeline import SyncPipeline
        from kactus_data.sources.http import HttpDataSource

        class FailSource(HttpDataSource):
            def sync(self, start_date, end_date, code):
                return SyncDataResponse(
                    success=False,
                    data_source="fail",
                    code=code,
                    start_date=str(start_date),
                    end_date=str(end_date),
                    error="Network error",
                    timestamp="2024-01-01",
                )

            def _format_request_date(self, d, is_end_date=False):
                return ""

            def _get_headers(self):
                return {}

            def _get_cookies(self):
                return {}

        source = FailSource("http://fail", "fail")
        storage = DuckDBStorage(str(tmp_path / "fail.duckdb"))
        table = Table(name="t", columns=[Column(name="x", data_type=DataType.STRING)])
        result = SyncPipeline(source, storage).run(
            table, "X", date(2024, 1, 1), date(2024, 1, 1)
        )
        assert result.success is False
        storage.close()
