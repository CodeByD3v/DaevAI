"""Unit tests for core/config.py's database configuration validation.

Regression coverage for a real bug: postgres_user/postgres_password
were previously unconditionally required (Field(...)), so a person
configuring the app entirely via DATABASE_URL -- a complete, valid way
to specify a connection -- would crash at boot with a confusing
ValidationError. See core/config.py's _require_a_complete_database_config
validator.
"""

from __future__ import annotations

import pytest

from core.config import Settings
from core.exceptions import ConfigError


def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set the other unconditionally-required fields so each test only
    has to vary the database-related ones."""
    monkeypatch.setenv("BINANCE_API_KEY", "test-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-secret")


class TestDatabaseUrlAlone:
    def test_database_url_alone_is_sufficient(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The exact scenario that used to crash: DATABASE_URL set,
        POSTGRES_USER/PASSWORD both absent."""
        _base_env(monkeypatch)
        monkeypatch.delenv("POSTGRES_USER", raising=False)
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
        monkeypatch.setenv(
            "DATABASE_URL", "postgresql+asyncpg://someone:somepass@myhost:5432/mydb"
        )

        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        assert settings.resolved_database_url == (
            "postgresql+asyncpg://someone:somepass@myhost:5432/mydb"
        )


class TestPostgresUserPasswordPair:
    def test_user_and_password_together_is_sufficient(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The original, still-supported path: no DATABASE_URL, both
        postgres_user and postgres_password set."""
        _base_env(monkeypatch)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("POSTGRES_USER", "daevai")
        monkeypatch.setenv("POSTGRES_PASSWORD", "changeme")

        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        assert "daevai:changeme" in settings.resolved_database_url


class TestNeitherProvided:
    def test_neither_database_url_nor_credentials_fails_clearly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should still fail -- there's genuinely no way to connect --
        but with a clear, actionable message, not a raw pydantic dump."""
        _base_env(monkeypatch)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.delenv("POSTGRES_USER", raising=False)
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

        with pytest.raises(Exception) as exc_info:
            Settings(_env_file=None)  # type: ignore[call-arg]
        message = str(exc_info.value)
        assert "DATABASE_URL" in message
        assert "POSTGRES_USER" in message or "POSTGRES_PASSWORD" in message

    def test_only_user_set_without_password_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Partial credentials (one of the pair, not both) should also
        fail -- POSTGRES_USER alone can't build a connection string."""
        _base_env(monkeypatch)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setenv("POSTGRES_USER", "daevai")
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

        with pytest.raises(Exception) as exc_info:
            Settings(_env_file=None)  # type: ignore[call-arg]
        assert "POSTGRES_PASSWORD" in str(exc_info.value)


class TestGetConfigErrorWrapping:
    def test_get_config_wraps_validation_failure_as_config_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """get_config() (the real entry point main.py uses) should wrap
        this into a clean ConfigError, matching how it already handles
        missing required fields.

        Prevents pydantic-settings from reading a real .env file that
        may exist in the actual project directory this test happens to
        run from -- without this, on a machine with a real .env
        containing real Postgres credentials (e.g. a developer's own
        working copy), those credentials would silently satisfy the
        Settings() call regardless of the monkeypatch.delenv() calls
        below, since pydantic-settings reads env_file from disk in
        addition to process environment variables. That made this test
        pass or fail depending on where/how it was run rather than on
        the code being tested -- confirmed by reproducing it directly
        against a real .env file before applying this fix.
        """
        from core import config as config_module

        monkeypatch.setitem(config_module.Settings.model_config, "env_file", None)

        _base_env(monkeypatch)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.delenv("POSTGRES_USER", raising=False)
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

        config_module.get_config.cache_clear()  # lru_cache -- avoid leaking into other tests
        try:
            with pytest.raises(ConfigError):
                config_module.get_config()
        finally:
            config_module.get_config.cache_clear()