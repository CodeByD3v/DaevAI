"""
Layered application configuration (base -> environment -> secrets).
Built on pydantic-settings; validated at import/startup so a bad config
fails fast instead of surfacing mid-trade. See docs/ARCHITECTURE.md §2.

Usage:
    from core.config import get_config
    config = get_config()
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.exceptions import ConfigError


class Environment(str, Enum):
    LOCAL = "local"
    PAPER = "paper"
    TESTNET = "testnet"
    LIVE = "live"


class Settings(BaseSettings):
    """All configuration is read from environment variables / .env.
    Field names match .env.example exactly."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- Environment --
    environment: Environment = Environment.LOCAL

    # -- Binance --
    binance_api_key: str = ""
    binance_api_secret: str = ""
    binance_execution_api_key: str = ""
    binance_execution_api_secret: str = ""
    binance_testnet: bool = True

    # -- Database --
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "daevai"
    postgres_user: str = "daevai"
    postgres_password: str = "changeme"
    database_url: str = ""

    # -- Logging --
    log_level: str = "INFO"
    log_format: str = "json"

    # -- Risk limits (Phase 5+, but validated here so bad values fail at boot) --
    max_risk_per_trade_pct: Decimal = Decimal("1.0")
    max_daily_loss_pct: Decimal = Decimal("3.0")
    max_concurrent_positions: int = 5
    max_leverage: int = 5

    # -- Alerts (optional) --
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""

    # -- Optional sentiment sources --
    cryptopanic_api_key: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""

    @field_validator("max_risk_per_trade_pct", "max_daily_loss_pct")
    @classmethod
    def _positive_pct(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("risk percentages must be positive")
        return v

    @field_validator("max_leverage")
    @classmethod
    def _sane_leverage(cls, v: int) -> int:
        if not (1 <= v <= 125):
            raise ValueError("max_leverage must be between 1 and 125 (Binance's own ceiling)")
        return v

    @property
    def resolved_database_url(self) -> str:
        """Explicit DATABASE_URL wins; otherwise built from the individual
        postgres_* fields so either style of .env works."""
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def require_execution_keys(self) -> None:
        """Call this before the Execution Service starts (Phase 6+). Keeping
        this check out of __init__ means Phases 0-5 can run with empty
        execution keys without failing config validation."""
        if not (self.binance_execution_api_key and self.binance_execution_api_secret):
            raise ConfigError(
                "BINANCE_EXECUTION_API_KEY / BINANCE_EXECUTION_API_SECRET are "
                "required before the Execution Service can start."
            )


@lru_cache
def get_config() -> Settings:
    """Cached singleton -- config is loaded and validated once per process."""
    try:
        return Settings()
    except Exception as exc:  # pydantic ValidationError, mainly
        raise ConfigError(f"Invalid configuration: {exc}") from exc