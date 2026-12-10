"""Tests for tools/check_database.py.

Two layers:
- Always-run unit tests for the pure helpers and the "database
  unreachable" path (no Postgres needed).
- Opt-in integration tests that run the real checks against a real
  Postgres. They are skipped unless DAEVAI_RUN_DB_TESTS=1, so a plain
  `pytest` never touches your database. To run them:

      alembic upgrade head
      DAEVAI_RUN_DB_TESTS=1 pytest tests/test_check_database.py        (bash)
      $env:DAEVAI_RUN_DB_TESTS=1; pytest tests/test_check_database.py  (PowerShell)

  They only write inside transactions that are rolled back.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "check_database.py"
spec = importlib.util.spec_from_file_location("check_database", _TOOL)
cd = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["check_database"] = cd
spec.loader.exec_module(cd)  # type: ignore[union-attr]

URL = "postgresql+asyncpg://daevai:s3cret%40x@localhost:5432/daevai"


class TestHelpers:
    def test_describe_url_never_leaks_the_password(self) -> None:
        out = cd.describe_url(URL)
        assert out == "localhost:5432/daevai as daevai"
        assert "s3cret" not in out

    def test_connection_refused_explains_service_and_port(self) -> None:
        msg = cd.explain_connect_error(ConnectionRefusedError("refused"), URL)
        assert "5432" in msg and "docker compose up -d" in msg and "Services" in msg

    def test_missing_database_gives_create_statement(self) -> None:
        exc = Exception('database "daevai" does not exist')
        assert "CREATE DATABASE daevai OWNER daevai;" in cd.explain_connect_error(exc, URL)

    def test_bad_password_is_recognised(self) -> None:
        exc = Exception('password authentication failed for user "daevai"')
        assert "POSTGRES_PASSWORD" in cd.explain_connect_error(exc, URL)

    def test_unknown_error_still_returns_guidance(self) -> None:
        assert "Unexpected error" in cd.explain_connect_error(ValueError("??"), URL)

    def test_alembic_head_is_the_newest_migration_file(self) -> None:
        """The head must be a revision no other migration lists as its down_revision."""
        import re

        versions = Path(__file__).resolve().parents[1] / "storage" / "migrations" / "versions"
        revs, downs = set(), set()
        for f in versions.glob("*.py"):
            text = f.read_text(encoding="utf-8")
            rev = re.search(r"^revision[^=]*=\s*['\"]([0-9a-f]+)['\"]", text, re.MULTILINE)
            down = re.search(r"^down_revision[^=]*=\s*['\"]([0-9a-f]+)['\"]", text, re.MULTILINE)
            revs.add(rev.group(1))  # type: ignore[union-attr]
            if down:
                downs.add(down.group(1))
        assert revs - downs == {cd._alembic_head()}

    def test_expected_tables_match_the_orm(self) -> None:
        import storage.models  # noqa: F401
        from core.database import Base

        assert set(cd.EXPECTED_TABLES) == set(Base.metadata.tables)

    def test_utf8_passes_the_encoding_check(self) -> None:
        assert cd.encoding_problem("UTF8") is None
        assert cd.encoding_problem("utf8") is None

    @pytest.mark.parametrize("enc", ["LATIN1", "WIN1252", "SQL_ASCII"])
    def test_non_utf8_fails_with_a_create_database_fix(self, enc: str) -> None:
        msg = cd.encoding_problem(enc)
        assert msg and enc in msg and "ENCODING 'UTF8' TEMPLATE template0" in msg

    def test_sentinel_symbol_is_non_ascii_like_real_binance_symbols(self) -> None:
        assert not cd._SENTINEL_SYMBOL.isascii()
        assert len(cd._SENTINEL_SYMBOL) <= 32

    def test_sentinel_value_would_have_overflowed_the_old_columns(self) -> None:
        assert cd._BIG_VALUE >= 10 ** (24 - 10)
        assert cd._BIG_VALUE < 10 ** (38 - 10)


class TestUnreachableDatabase:
    async def test_run_checks_fails_cleanly_with_an_action(self, monkeypatch, capsys) -> None:
        monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
        monkeypatch.setenv("POSTGRES_PORT", "1")  # nothing listens here
        monkeypatch.setenv("POSTGRES_USER", "u")
        monkeypatch.setenv("POSTGRES_PASSWORD", "p")
        monkeypatch.setenv("BINANCE_API_KEY", "k")
        monkeypatch.setenv("BINANCE_API_SECRET", "s")
        monkeypatch.delenv("DATABASE_URL", raising=False)
        from core import config

        getattr(config.get_config, "cache_clear", lambda: None)()
        try:
            results = await cd.run_checks()
        finally:
            getattr(config.get_config, "cache_clear", lambda: None)()
        assert [r.status for r in results] == [cd.OK, cd.FAIL]
        assert "Nothing is listening" in results[-1].action
        assert "ACTION:" in capsys.readouterr().out


requires_db = pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 to test against your real Postgres",
)


@requires_db
class TestAgainstRealPostgres:
    async def test_every_check_passes(self) -> None:
        results = await cd.run_checks()
        failed = [f"{r.name}: {r.detail} -> {r.action}" for r in results if r.status == cd.FAIL]
        assert not failed, "\n".join(failed)
        assert any(r.name == "Round-trip" and r.status == cd.OK for r in results)

    async def test_partition_helpers_create_old_and_future_partitions(self) -> None:
        """ensure_partitions_covering / ensure_future_partitions against a
        live server. DDL is transactional in Postgres, so the rollback
        removes the partitions again -- nothing persists."""
        from core.config import get_config
        from core.database import Database
        from storage.partitions import (
            ensure_future_partitions,
            ensure_partitions_covering,
        )

        jan_2021_ms, feb_2021_ms = 1_609_545_600_000, 1_612_224_000_000 + 86_400_000  # inside Jan / Feb
        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                try:
                    n = await ensure_partitions_covering(  # candles: monthly
                        session, table="candles", start_ms=jan_2021_ms, end_ms=feb_2021_ms,
                    )
                    assert n == 2
                    assert await ensure_partitions_covering(  # idempotent
                        session, table="candles", start_ms=jan_2021_ms, end_ms=feb_2021_ms,
                    ) == 2
                    assert await cd._has_partition_for(session, "candles", jan_2021_ms)
                    # trades: one partition per day
                    assert await ensure_partitions_covering(
                        session, table="trades", start_ms=jan_2021_ms, end_ms=jan_2021_ms + 2 * 86_400_000,
                    ) == 3
                    assert await cd._has_partition_for(session, "trades", jan_2021_ms)
                    assert await ensure_future_partitions(session, table="candles", months_ahead=2) == 3
                    assert await cd._has_partition_for(session, "candles", int(time.time() * 1000))
                finally:
                    await session.rollback()
        finally:
            await db.stop()