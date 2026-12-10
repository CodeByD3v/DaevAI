"""Trades retention (option B): daily partitions, expiry selection, the
hourly job, and the TRADES_RETENTION_DAYS setting.

The SQL against real Postgres is covered by the opt-in class at the
bottom (DAEVAI_RUN_DB_TESTS=1; rolled back, nothing persists)."""

from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from core.config import Settings
from core.events import EventBus
from storage import persistence_service as ps
from storage.partitions import (
    DAY_MS,
    PartitionInfo,
    day_bounds_between_ms,
    day_bounds_ms,
    drop_expired_partitions,
    expired_partitions,
    parse_partition_bound,
)

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "f2c6e8b1d493_trades_daily_partitions.py"
)


def _ms(y, m, d, h=0) -> int:
    return int(datetime(y, m, d, h, tzinfo=UTC).timestamp() * 1000)


class TestDayBounds:
    def test_one_partition_per_utc_day_contiguous(self) -> None:
        bounds = day_bounds_between_ms(_ms(2026, 10, 30, 13), _ms(2026, 11, 2, 1))
        assert [b[2] for b in bounds] == ["2026_10_30", "2026_10_31", "2026_11_01", "2026_11_02"]
        assert all(end - start == DAY_MS for start, end, _ in bounds)
        for (_, end, _), (nxt, _, _) in pairwise(bounds):
            assert end == nxt

    def test_first_bound_contains_the_start_instant(self) -> None:
        start = _ms(2026, 10, 30, 13)
        first = day_bounds_between_ms(start, start)[0]
        assert first[0] <= start < first[1]

    def test_day_bounds_ms_starts_today_and_covers_days_ahead(self) -> None:
        anchor = datetime(2026, 10, 25, 20, 0, tzinfo=UTC)
        bounds = day_bounds_ms(days_ahead=7, anchor=anchor)
        assert bounds[0][2] == "2026_10_25" and bounds[-1][2] == "2026_11_01"
        assert len(bounds) == 8

    def test_rejects_reversed_range(self) -> None:
        with pytest.raises(ValueError):
            day_bounds_between_ms(2, 1)


_PARTS = [
    PartitionInfo("trades_2026_09", _ms(2026, 9, 1), _ms(2026, 10, 1)),
    PartitionInfo("trades_2026_10_10", _ms(2026, 10, 10), _ms(2026, 10, 11)),
    PartitionInfo("trades_2026_10_11", _ms(2026, 10, 11), _ms(2026, 10, 12)),
    PartitionInfo("trades_2026_10_12", _ms(2026, 10, 12), _ms(2026, 10, 13)),
]


class TestExpiry:
    def test_only_partitions_entirely_before_the_cutoff_expire(self) -> None:
        cutoff = _ms(2026, 10, 11, 12)  # noon on the 11th
        names = [p.name for p in expired_partitions(_PARTS, cutoff)]
        assert names == ["trades_2026_09", "trades_2026_10_10"]  # the 11th still has newer data

    def test_cutoff_exactly_on_a_boundary_expires_the_partition_before_it(self) -> None:
        names = [p.name for p in expired_partitions(_PARTS, _ms(2026, 10, 11))]
        assert "trades_2026_10_10" in names and "trades_2026_10_11" not in names

    def test_nothing_expires_when_all_data_is_recent(self) -> None:
        assert expired_partitions(_PARTS, _ms(2026, 8, 1)) == []

    def test_a_wide_partition_with_one_recent_day_is_kept(self) -> None:
        wide = PartitionInfo("trades_2026_10", _ms(2026, 10, 1), _ms(2026, 10, 26))
        assert expired_partitions([wide], _ms(2026, 10, 20)) == []


class TestBoundParsing:
    def test_parses_postgres_bound_text(self) -> None:
        assert parse_partition_bound("FOR VALUES FROM ('1788220800000') TO ('1790812800000')") == (
            1788220800000, 1790812800000,
        )

    def test_default_partition_is_ignored(self) -> None:
        assert parse_partition_bound("DEFAULT") is None


class TestDropSafety:
    async def test_future_cutoff_is_refused_before_touching_the_database(self) -> None:
        session = AsyncMock()
        with pytest.raises(ValueError, match="future"):
            await drop_expired_partitions(session, table="trades", cutoff_ms=10_000, now_ms=5_000)
        session.execute.assert_not_called()

    async def test_unpartitioned_table_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            await drop_expired_partitions(AsyncMock(), table="funding_rates", cutoff_ms=1, now_ms=2)


class _FakeDb:
    @asynccontextmanager
    async def session(self):
        yield AsyncMock()


class TestRetentionJob:
    def _service(self, days, clock=lambda: 10 * DAY_MS):
        return ps.StorageService(EventBus(), _FakeDb(), trades_retention_days=days, clock_ms=clock)

    async def test_cutoff_is_now_minus_n_days_and_only_trades_are_touched(self, monkeypatch) -> None:
        seen = {}  # type: ignore[var-annotated]

        async def fake_drop(session, *, table, cutoff_ms, now_ms=None):
            seen.update(table=table, cutoff_ms=cutoff_ms, now_ms=now_ms)
            return [("trades_2026_10_01", 2048)]

        monkeypatch.setattr(ps, "drop_expired_partitions", fake_drop)
        await self._service(3)._apply_trades_retention()
        assert seen == {"table": "trades", "cutoff_ms": 7 * DAY_MS, "now_ms": 10 * DAY_MS}

    async def test_zero_days_means_keep_forever(self, monkeypatch) -> None:
        called = AsyncMock()
        monkeypatch.setattr(ps, "drop_expired_partitions", called)
        await self._service(0)._apply_trades_retention()
        called.assert_not_called()

    async def test_a_failure_is_swallowed_and_retried_next_run(self, monkeypatch) -> None:
        async def boom(*_a, **_k):
            raise RuntimeError("db down")

        monkeypatch.setattr(ps, "drop_expired_partitions", boom)
        await self._service(3)._apply_trades_retention()  # must not raise

    async def test_job_is_only_scheduled_when_retention_is_enabled(self) -> None:
        for days, expected in ((0, False), (14, True)):
            svc = ps.StorageService(EventBus(), _FakeDb(), trades_retention_days=days)  # type: ignore[arg-type]
            await svc.start()
            try:
                names = [j.name for j in svc._scheduler._jobs]
                assert ("trades_retention" in names) is expected
            finally:
                await svc.stop()


class TestSetting:
    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch):
        monkeypatch.setenv("BINANCE_API_KEY", "k")
        monkeypatch.setenv("BINANCE_API_SECRET", "s")
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h:5432/d")
        monkeypatch.delenv("TRADES_RETENTION_DAYS", raising=False)

    def test_default_keeps_everything(self) -> None:
        assert Settings(_env_file=None).trades_retention_days == 0  # type: ignore[call-arg]

    def test_value_is_read_from_env(self, monkeypatch) -> None:
        monkeypatch.setenv("TRADES_RETENTION_DAYS", "14")
        assert Settings(_env_file=None).trades_retention_days == 14  # type: ignore[call-arg]

    @pytest.mark.parametrize("bad", ["-1", "4000"])
    def test_out_of_range_values_fail_at_boot(self, monkeypatch, bad) -> None:
        monkeypatch.setenv("TRADES_RETENTION_DAYS", bad)
        with pytest.raises(Exception, match="trades_retention_days"):
            Settings(_env_file=None)  # type: ignore[call-arg]

    def test_env_example_documents_the_setting_with_the_safe_default(self) -> None:
        text = (Path(__file__).resolve().parents[1] / ".env.example").read_text()
        assert re.search(r"^TRADES_RETENTION_DAYS=0$", text, re.MULTILINE)


class TestMigration:
    def test_chain_and_noop_downgrade(self) -> None:
        sql = _MIGRATION.read_text()
        assert 'down_revision: str | Sequence[str] | None = "e7a4c9d2b581"' in sql
        assert re.search(r"def downgrade\(\) -> None:\n.*\n    pass", sql, re.DOTALL)


requires_db = pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 to run against your real Postgres",
)


@requires_db
class TestAgainstRealPostgres:
    async def test_daily_partitions_are_created_listed_and_dropped(self) -> None:
        """Creates daily partitions in 2021, lists and expires them, all
        inside a transaction that is rolled back."""
        from sqlalchemy import text

        from core.config import get_config
        from core.database import Database
        from storage.partitions import ensure_partitions_covering, list_partitions

        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                try:
                    start = _ms(2021, 1, 1)
                    await ensure_partitions_covering(
                        session, table="trades", start_ms=start, end_ms=start + 4 * DAY_MS,
                    )
                    await session.execute(
                        text("INSERT INTO trades VALUES ('ZZTEST', 1, :t, 1, 1, false)"),
                        {"t": start + 2 * DAY_MS + 5},
                    )
                    names = [p.name for p in await list_partitions(session, "trades")]
                    assert "trades_2021_01_01" in names and "trades_2021_01_05" in names
                    dropped = await drop_expired_partitions(
                        session, table="trades", cutoff_ms=start + 3 * DAY_MS,
                    )
                    dropped_names = [n for n, _ in dropped]
                    assert "trades_2021_01_03" in dropped_names     # the day holding our row
                    assert "trades_2021_01_04" not in dropped_names  # starts exactly at the cutoff
                    left = (await session.execute(
                        text("SELECT count(*) FROM trades WHERE symbol = 'ZZTEST'"))).scalar_one()
                    assert left == 0
                finally:
                    await session.rollback()
        finally:
            await db.stop()