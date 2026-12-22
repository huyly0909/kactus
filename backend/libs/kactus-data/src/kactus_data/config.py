"""
kactus-data settings.

``DataSettings`` inherits ``CommonSettings`` from kactus-common and adds
data-specific configuration (DNSE credentials, the legacy mihong token).

Standalone usage (kactus-data CLI)::

    from kactus_data.config import get_settings

    settings = get_settings()
    print(settings.db_path)       # from .env or default
    print(settings.dnse_configured)

When kactus-fin inherits ``DataSettings``, the fin ``.env`` file
supplies values for all inherited fields — ``get_settings()`` in
kactus-data is NOT called in that scenario.
"""

from functools import lru_cache
from typing import ClassVar

from kactus_common.config import CommonSettings, register_settings
from kactus_stock_vn.dnse.const import DEFAULT_BASE_URL
from pydantic_settings import SettingsConfigDict


class DataSettings(CommonSettings):
    """Settings owned by kactus-data.

    Inherits all ``CommonSettings`` fields (database_url, db_path, etc.)
    and adds data-pipeline-specific configuration.

    When used standalone (via ``get_settings()``), loads ``.env`` with
    the ``KACTUS_`` prefix.  When inherited by a downstream package
    (e.g. kactus-fin), that package's ``model_config`` takes precedence.
    """

    INSTALLED_PACKAGES: ClassVar[list[str]] = CommonSettings.INSTALLED_PACKAGES + [
        "kactus_data"
    ]

    # DNSE OpenAPI V2 credentials (``KACTUS_DNSE_API_KEY`` /
    # ``KACTUS_DNSE_API_SECRET``), issued at entradex.dnse.com.vn → Thông tin
    # tài khoản → LightSpeed API (docs/dnse/01). Every
    # market-data route is HMAC-signed — there is no anonymous tier — so with
    # either one empty the data plane still boots and crawls gold, but every
    # stock crawl fails with "not configured" as its reason.
    dnse_api_key: str = ""
    dnse_api_secret: str = ""
    # ``KACTUS_DNSE_BASE_URL`` — the sandbox (``https://sb-openapi.dnse.com.vn``)
    # serves simulated data under its own key.
    dnse_base_url: str = DEFAULT_BASE_URL

    # Legacy mihong.vn XSRF token (``KACTUS_MIHONG_XSRF_TOKEN``).  No longer
    # required: the current api.mihong.vn endpoint is unauthenticated and the
    # gold crawl prefers sjc.com.vn anyway.  Kept so existing .env files and the
    # kactus-fin wiring keep loading; safe to leave empty.
    mihong_xsrf_token: str = ""

    @property
    def dnse_configured(self) -> bool:
        return bool(self.dnse_api_key and self.dnse_api_secret)

    model_config = SettingsConfigDict(
        env_prefix="KACTUS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> DataSettings:
    """Return cached DataSettings and register in the global registry.

    Called automatically when kactus-data runs standalone (CLI).
    NOT called when kactus-fin inherits DataSettings — fin has its own
    ``get_settings()`` that registers fin's Settings instead.
    """
    s = DataSettings()
    register_settings(s)
    return s
