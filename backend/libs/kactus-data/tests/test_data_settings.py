"""Tests for kactus-data settings: DataSettings and get_settings."""

from kactus_common.config import BaseKactusSettings, CommonSettings, clear_settings
from kactus_common.config import get_settings as get_global_settings
from kactus_data.config import DataSettings, get_settings


class TestDataSettings:
    """Tests for DataSettings (inherits CommonSettings)."""

    def test_inherits_common(self):
        s = DataSettings()
        assert isinstance(s, CommonSettings)
        assert isinstance(s, BaseKactusSettings)

    def test_default_values(self):
        s = DataSettings()
        assert s.db_path == "kactus.duckdb"
        assert s.dnse_base_url == "https://openapi.dnse.com.vn"
        assert s.database_url == "postgresql://kactus:kactus@localhost:5432/kactus"
        assert s.app_env == "dev"

    def test_override_values(self):
        s = DataSettings(dnse_api_key="k", dnse_api_secret="s", db_path="/tmp/x.duckdb")
        assert s.dnse_api_key == "k"
        assert s.db_path == "/tmp/x.duckdb"

    def test_dnse_configured_needs_key_and_secret(self):
        """A key without its secret cannot sign anything — still unconfigured."""
        assert (
            DataSettings(dnse_api_key="", dnse_api_secret="").dnse_configured is False
        )
        assert (
            DataSettings(dnse_api_key="k", dnse_api_secret="").dnse_configured is False
        )
        assert (
            DataSettings(dnse_api_key="k", dnse_api_secret="s").dnse_configured is True
        )

    def test_vnstock_settings_are_gone(self):
        """The vnstock knobs were removed, not left dangling (extra=ignore)."""
        s = DataSettings(data_source="VCI", vnstock_api_key="x")
        assert not hasattr(s, "data_source")
        assert not hasattr(s, "vnstock_api_key")

    def test_env_prefix(self):
        """DataSettings uses KACTUS_ prefix for env vars."""
        assert DataSettings.model_config["env_prefix"] == "KACTUS_"

    def test_env_override(self, monkeypatch):
        """Env vars with KACTUS_ prefix override defaults."""
        monkeypatch.setenv("KACTUS_DNSE_API_KEY", "env-key")
        monkeypatch.setenv("KACTUS_DB_PATH", "/data/custom.duckdb")
        s = DataSettings()
        assert s.dnse_api_key == "env-key"
        assert s.db_path == "/data/custom.duckdb"

    def test_extra_fields_ignored(self):
        s = DataSettings(unknown="ignored")
        assert not hasattr(s, "unknown")

    def test_mro(self):
        """Verify the method resolution order."""
        mro_names = [c.__name__ for c in DataSettings.__mro__]
        assert mro_names.index("DataSettings") < mro_names.index("CommonSettings")
        assert mro_names.index("CommonSettings") < mro_names.index("BaseKactusSettings")


class TestDataGetSettings:
    """Tests for DataSettings get_settings() with auto-registration."""

    def setup_method(self):
        clear_settings()
        get_settings.cache_clear()

    def teardown_method(self):
        clear_settings()
        get_settings.cache_clear()

    def test_returns_data_settings(self):
        s = get_settings()
        assert isinstance(s, DataSettings)

    def test_auto_registers_in_global_registry(self):
        s = get_settings()
        global_s = get_global_settings()
        assert global_s is s

    def test_cached(self):
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2
