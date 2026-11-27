"""Regression tests for defects found in the independent P0-A review."""
from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage/migrations/versions/f4a1c9d2e730_candle_quality_and_stream_recovery.py"
)


class TestOverwriteGuardNeedsNoConfig:
    @pytest.mark.asyncio
    async def test_refused_before_config_is_loaded(self, monkeypatch, capsys) -> None:
        from tools import backfill_history

        def boom():  # config must not be consulted for a refused destructive request
            raise AssertionError("get_config called before the --overwrite guard")

        monkeypatch.setattr(backfill_history, "get_config", boom)
        args = SimpleNamespace(
            symbols="BTCUSDT", timeframe="1m", data_type="candles",
            start=None, end=None, days_back=1, overwrite=True,
        )
        with pytest.raises(SystemExit) as exc:
            await backfill_history.run(args)  # type: ignore[arg-type]
        assert exc.value.code == 2
        assert "--overwrite" in capsys.readouterr().err


class TestDowngradeNeverDeletes:
    def test_downgrade_has_no_delete_statement(self) -> None:
        source = MIGRATION.read_text()
        downgrade = source[source.index("def downgrade"):]
        assert not re.search(r"\bDELETE\s+FROM\b", downgrade, re.IGNORECASE)

    def test_downgrade_refuses_connection_only_duplicates(self) -> None:
        source = MIGRATION.read_text()
        downgrade = source[source.index("def downgrade"):]
        assert "RAISE EXCEPTION" in downgrade
        assert "HAVING count(*) > 1" in downgrade
        # the guard must run before the primary key is replaced
        assert downgrade.index("RAISE EXCEPTION") < downgrade.index("ADD CONSTRAINT stream_gaps_pkey")


@pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 against an isolated DB at head f4a1c9d2e730",
)
class TestReturnToP0AAfterRollback:
    """Rows written by the rollback release (empty connection_id, schema-default recovery
    columns) must coexist with P0-A rows and be handled idempotently by the P0-A writer."""

    @pytest.mark.asyncio
    async def test_same_start_different_connections_are_all_retained(self) -> None:
        from sqlalchemy import text

        from core.config import get_config
        from core.database import Database
        from market.events import StreamGapEvent
        from storage import repository

        def gap(connection_id: str, **extra):
            return StreamGapEvent(
                timestamp_ms=900, stream="zz_p0a_rb", started_ms=500, ended_ms=900, reason="t",
                connection_id=connection_id, **extra,
            )

        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                try:
                    legacy = gap("")  # shape produced by the rollback release
                    a = gap("conn-a", recoverable=True, recovery_status="UNRESOLVED")
                    b = gap("conn-b", recoverable=True, recovery_status="RECOVERED")
                    first = await repository.upsert_stream_gaps(session, [legacy, a, b])
                    retry = await repository.upsert_stream_gaps(session, [legacy, a, b])
                    assert (first, retry) == (3, 0)
                    rows = (await session.execute(text(
                        "SELECT connection_id, recovery_status FROM stream_gaps "
                        "WHERE stream='zz_p0a_rb' ORDER BY connection_id"
                    ))).all()
                    assert [tuple(r) for r in rows] == [
                        ("", "NOT_RECOVERABLE"), ("conn-a", "UNRESOLVED"), ("conn-b", "RECOVERED"),
                    ]
                finally:
                    await session.rollback()
        finally:
            await db.stop()
