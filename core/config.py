"""
Layered application configuration (base -> environment -> secrets).
Built on pydantic-settings; validated at import/startup so a bad config
fails fast instead of surfacing mid-trade. See docs/ARCHITECTURE.md §2.

Two things this module enforces on top of plain pydantic-settings:

1. REQUIRED fields have no default. If they're missing from .env, get_config()
   raises a single clear ConfigError naming exactly which .env keys are
   missing, instead of either silently running with an empty/insecure
   default or a verbose raw pydantic ValidationError.
2. PROTECTED (secret) fields use pydantic's SecretStr. Their raw value
   never appears in a repr(), str(), log line, or traceback -- it prints
   as `SecretStr('**********')` everywhere except the one call site that
   explicitly does `.get_secret_value()` to actually use it.

Usage:
    from core.config import get_config
    config = get_config()
    config.postgres_password.get_secret_value()   # only when actually needed
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.exceptions import ConfigError


class Environment(str, Enum):
    LOCAL = "local"
    PAPER = "paper"
    TESTNET = "testnet"
    LIVE = "live"


class Settings(BaseSettings):
    """All configuration is read from environment variables / .env.
    Field names match .env.example exactly (case-insensitive)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- Environment --
    environment: Environment = Environment.LOCAL

    # -- Binance (REQUIRED, PROTECTED) --
    # Read-only market-data key. Required from Phase 1 onward -- there is
    # no safe default for an API credential, so this must come from .env.
    binance_api_key: SecretStr = Field(...)
    binance_api_secret: SecretStr = Field(...)

    # Trading-enabled key. Deliberately NOT required here -- Phases 0-5
    # never touch it. Enforced separately by require_execution_keys()
    # right before the Execution Service starts (Phase 6+), so a paper/
    # backtest run never needs a live-trading credential to boot at all.
    binance_execution_api_key: SecretStr = SecretStr("")
    binance_execution_api_secret: SecretStr = SecretStr("")

    binance_testnet: bool = True

    # -- Database --
    # postgres_host/port/db have sane structural defaults since they're
    # not secrets. postgres_user/password are conditionally required --
    # see the model_validator below: either DATABASE_URL is set on its
    # own, or both of these must be set. Neither is unconditionally
    # required here (unlike binance_api_key/secret above), because doing
    # so would make it impossible to configure the app via DATABASE_URL
    # alone -- a valid, complete way to specify a connection -- without
    # ALSO being forced to fill in two fields that resolved_database_url
    # would then just ignore.
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "daevai"
    postgres_user: SecretStr = SecretStr("")
    postgres_password: SecretStr = SecretStr("")

    # Optional full override -- if set, wins over the postgres_* fields above.
    database_url: SecretStr = SecretStr("")

    # -- Optional collectors --
    # Forced-liquidation stream (!forceOrder@arr). On by default; it is a
    # low-volume snapshot feed (Binance sends only the latest liquidation
    # per symbol per second, so counts are a lower bound).
    collect_liquidations: bool = True

    # -- Paper trading (Phase 4) --
    # OFF by default. When on, the EMA-cross strategy trades a SIMULATED account from live closed
    # candles (no orders ever reach Binance). Refused when ENVIRONMENT=live.
    paper_trading_enabled: bool = False
    paper_timeframe: str = "1h"
    paper_universe: str = "usdt-perp-crypto"   # same rule as the backtester; "all" trades every symbol
    paper_symbols: str = ""              # comma-separated; empty = every symbol the collector sees
    paper_initial_balance: float = 10000.0
    paper_risk_per_trade: float = 0.01
    paper_leverage: float = 3.0
    paper_max_positions: int = 10
    paper_latency_ms: int = 300
    # An old complete candle can warm/rebuild strategy state but its original
    # entry assumptions are stale. This age is measured from candle close.
    paper_entry_max_age_seconds: int = 120
    # Expiry exits wait for a current mark observation and never price from a
    # historical candle. Mark feeds normally update every few seconds.
    paper_expiry_mark_max_age_seconds: int = 15

    # -- Data retention --
    # Raw trade ticks are ~80% of stored volume. 0 (default) keeps every
    # trade forever; N > 0 drops whole daily trade partitions that lie
    # entirely older than N days (checked hourly). Candles, funding, open
    # interest, mark prices and symbols are never touched by this setting.
    trades_retention_days: int = 0
    # Mark price snapshots arrive about every 3 s per symbol (~3.8 GB/day
    # for ~800 symbols). 0 (default) stores every update; N > 0 stores at
    # most one per symbol per N seconds (the first update seen in each
    # wall-clock N-second window), e.g. 60 -> ~0.13 GB/day. The 3 s detail
    # cannot be re-fetched from Binance later; minute-level mark price
    # history can (tools/backfill_history.py --data-type mark_price).
    mark_price_sample_seconds: int = 0

    # -- Logging --
    log_level: str = "INFO"
    log_format: str = "json"

    # -- Reserved Phase 5 risk settings (validated at boot, unused by paper sizing) --
    max_risk_per_trade_pct: Decimal = Decimal("1.0")
    max_daily_loss_pct: Decimal = Decimal("3.0")
    max_concurrent_positions: int = 5
    max_leverage: int = 5

    # -- Alerts (optional, PROTECTED where secret) --
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    discord_webhook_url: SecretStr = SecretStr("")

    # -- Optional sentiment sources (optional, PROTECTED where secret) --
    cryptopanic_api_key: SecretStr = SecretStr("")
    reddit_client_id: str = ""
    reddit_client_secret: SecretStr = SecretStr("")

    @field_validator("max_risk_per_trade_pct", "max_daily_loss_pct")
    @classmethod
    def _positive_pct(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("risk percentages must be positive")
        return v

    @field_validator("trades_retention_days")
    @classmethod
    def _sane_retention(cls, v: int) -> int:
        if v != 0 and not (1 <= v <= 3650):
            raise ValueError(
                "trades_retention_days must be 0 (keep forever) or between 1 and 3650"
            )
        return v

    @field_validator("paper_entry_max_age_seconds", "paper_expiry_mark_max_age_seconds")
    @classmethod
    def _positive_paper_data_ages(cls, v: int) -> int:
        if v < 1 or v > 86_400:
            raise ValueError("paper data ages must be between 1 and 86400 seconds")
        return v

    @field_validator("mark_price_sample_seconds")
    @classmethod
    def _sane_mark_sampling(cls, v: int) -> int:
        if v != 0 and not (1 <= v <= 3600):
            raise ValueError(
                "mark_price_sample_seconds must be 0 (store every update) or between 1 and 3600"
            )
        return v

    @field_validator("max_leverage")
    @classmethod
    def _sane_leverage(cls, v: int) -> int:
        if not (1 <= v <= 125):
            raise ValueError("max_leverage must be between 1 and 125 (Binance's own ceiling)")
        return v

    @model_validator(mode="after")
    def _require_a_complete_database_config(self) -> Settings:
        """Exactly one of two things must fully specify the database
        connection: DATABASE_URL on its own, or both POSTGRES_USER and
        POSTGRES_PASSWORD together. Enforced here (after all fields are
        parsed) rather than via Field(...) on postgres_user/password
        directly, because Field(...) would make them unconditionally
        required even when a person deliberately configures the app via
        DATABASE_URL alone -- a genuinely complete, valid configuration
        that resolved_database_url already knows how to prefer."""
        has_url = bool(self.database_url.get_secret_value())
        has_user = bool(self.postgres_user.get_secret_value())
        has_password = bool(self.postgres_password.get_secret_value())

        if has_url:
            return self  # DATABASE_URL alone is sufficient, regardless of the rest

        if has_user and has_password:
            return self  # postgres_user + postgres_password together are sufficient

        missing = []
        if not has_user:
            missing.append("POSTGRES_USER")
        if not has_password:
            missing.append("POSTGRES_PASSWORD")
        raise ValueError(
            "Database is not fully configured: set DATABASE_URL, or set both "
            "POSTGRES_USER and POSTGRES_PASSWORD together (currently missing: "
            + ", ".join(missing) + ") -- see .env.example."
        )

    @property
    def resolved_database_url(self) -> str:
        """Explicit DATABASE_URL wins; otherwise built from the individual
        postgres_* fields so either style of .env works.

        A plain `postgres://` or `postgresql://` URL (no driver suffix) is
        auto-corrected to `postgresql+asyncpg://` -- SQLAlchemy's async
        engine otherwise silently falls back to the sync `psycopg2` driver
        if one happens to be installed, and fails with a confusing error
        ("The asyncio extension requires an async driver") instead of a
        clear one.
        """
        url = self.database_url.get_secret_value()
        if url:
            if url.startswith("postgres://"):
                return "postgresql+asyncpg://" + url[len("postgres://"):]
            if url.startswith("postgresql://"):
                return "postgresql+asyncpg://" + url[len("postgresql://"):]
            return url
        user = self.postgres_user.get_secret_value()
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+asyncpg://{user}:{quote_plus(password)}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def require_execution_keys(self) -> None:
        """Call this before the Execution Service starts (Phase 6+). Keeping
        this check out of __init__ means Phases 0-5 can run without an
        execution key without failing config validation."""
        if not (
            self.binance_execution_api_key.get_secret_value()
            and self.binance_execution_api_secret.get_secret_value()
        ):
            raise ConfigError(
                "BINANCE_EXECUTION_API_KEY / BINANCE_EXECUTION_API_SECRET are "
                "required before the Execution Service can start."
            )

    def loaded_summary(self) -> dict[str, str]:
        """Which config groups are present, without ever revealing a
        secret value -- safe to log at boot. See main.py."""
        return {
            "environment": self.environment.value,
            "binance_market_data_key": "set" if self.binance_api_key.get_secret_value() else "MISSING",
            "binance_execution_key": "set" if self.binance_execution_api_key.get_secret_value() else "not set (ok before Phase 6)",
            "database": "set" if (self.postgres_password.get_secret_value() or self.database_url.get_secret_value()) else "MISSING",
            "paper_trading": f"on ({self.paper_timeframe})" if self.paper_trading_enabled else "off",
            "paper_risk_per_trade": str(self.paper_risk_per_trade),
            "paper_leverage": str(self.paper_leverage),
            "paper_max_positions": str(self.paper_max_positions),
            "liquidations": "collected" if self.collect_liquidations else "off",
            "trades_retention": (
                f"{self.trades_retention_days} days" if self.trades_retention_days else "keep forever"
            ),
            "mark_price_sampling": (
                f"one per symbol per {self.mark_price_sample_seconds}s"
                if self.mark_price_sample_seconds else "every update"
            ),
            "telegram_alerts": "set" if self.telegram_bot_token.get_secret_value() else "not set (optional)",
            "discord_alerts": "set" if self.discord_webhook_url.get_secret_value() else "not set (optional)",
        }


@lru_cache
def get_config() -> Settings:
    """Cached singleton -- config is loaded and validated once per process."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        missing = [
            str(err["loc"][0]).upper()
            for err in exc.errors()
            if err["type"] == "missing"
        ]
        if missing:
            raise ConfigError(
                "Missing required .env values: " + ", ".join(missing) +
                ". Copy .env.example to .env and fill these in."
            ) from exc
        raise ConfigError(f"Invalid configuration: {exc}") from exc
