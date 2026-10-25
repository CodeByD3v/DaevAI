"""Unit tests for storage/partitions.py -- month-bound math and DDL text,
no real Postgres required (the actual PARTITION BY execution path is
exercised only against real Postgres -- see docs/ROADMAP.md Phase 2)."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import pairwise

from storage.partitions import (
    _days_in_bound,
    _expected_days,
    ddl_create_partition,
    ddl_create_partitioned_parent,
    ensure_partitions_covering,
    month_bounds_between_ms,
    month_bounds_ms,
)


class TestMonthBoundsMs:
    def test_returns_expected_number_of_months(self) -> None:
        bounds = month_bounds_ms(months_back=1, months_ahead=2)
        assert len(bounds) == 1 + 2 + 1  # back + ahead + the current month itself

    def test_bounds_are_contiguous(self) -> None:
        bounds = month_bounds_ms(months_back=0, months_ahead=5)
        for (_, end_ms, _), (next_start_ms, _, _) in pairwise(bounds):
            assert end_ms == next_start_ms

    def test_suffix_format(self) -> None:
        anchor = datetime(2026, 3, 15, tzinfo=timezone.utc)
        bounds = month_bounds_ms(months_back=0, months_ahead=0, anchor=anchor)
        assert bounds[0][2] == "2026_03"

    def test_each_bound_covers_the_right_number_of_days(self) -> None:
        anchor = datetime(2026, 1, 1, tzinfo=timezone.utc)
        bounds = month_bounds_ms(months_back=0, months_ahead=3, anchor=anchor)
        for start_ms, end_ms, suffix in bounds:
            year, month = (int(p) for p in suffix.split("_"))
            assert _days_in_bound(start_ms, end_ms) == _expected_days(year, month)

    def test_handles_december_year_rollover(self) -> None:
        anchor = datetime(2026, 12, 10, tzinfo=timezone.utc)
        bounds = month_bounds_ms(months_back=0, months_ahead=1, anchor=anchor)
        suffixes = [b[2] for b in bounds]
        assert suffixes == ["2026_12", "2027_01"]


class TestDdlHelpers:
    def test_create_partitioned_parent_includes_partition_by(self) -> None:
        ddl = ddl_create_partitioned_parent("candles", "symbol VARCHAR(32)", "open_time_ms")
        assert "PARTITION BY RANGE (open_time_ms)" in ddl
        assert "CREATE TABLE IF NOT EXISTS candles" in ddl

    def test_create_partition_includes_bounds(self) -> None:
        ddl = ddl_create_partition("candles", "2026_03", 1000, 2000)
        assert "candles_2026_03" in ddl
        assert "PARTITION OF candles" in ddl
        assert "FROM (1000) TO (2000)" in ddl


class TestMonthBoundsBetween:
    def _ms(self, y, m, d=1):
        return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)

    def test_covers_every_month_across_years(self) -> None:
        # Regression: backfilling years of history needs partitions far
        # outside the migration's "now"-centred window.
        b = month_bounds_between_ms(self._ms(2019, 9, 15), self._ms(2026, 10, 20))
        assert b[0][2] == "2019_09" and b[-1][2] == "2026_10"
        assert len(b) == 7 * 12 + 2  # Sep 2019 .. Oct 2026 inclusive
        for (_, end_ms, _), (nxt_start, _, _) in pairwise(b):
            assert end_ms == nxt_start

    def test_single_month(self) -> None:
        assert [x[2] for x in month_bounds_between_ms(self._ms(2026, 3, 2), self._ms(2026, 3, 9))] == ["2026_03"]

    def test_rejects_reversed_range(self) -> None:
        import pytest

        with pytest.raises(ValueError):
            month_bounds_between_ms(2, 1)


class TestEnsurePartitionsCovering:
    async def test_executes_one_ddl_per_month(self, monkeypatch) -> None:
        from unittest.mock import AsyncMock

        from storage import partitions

        async def _none(*_a, **_k):
            return []

        monkeypatch.setattr(partitions, "list_partitions", _none)
        session = AsyncMock()
        start = int(datetime(2025, 11, 5, tzinfo=timezone.utc).timestamp() * 1000)
        end = int(datetime(2026, 2, 5, tzinfo=timezone.utc).timestamp() * 1000)
        n = await ensure_partitions_covering(session, table="candles", start_ms=start, end_ms=end)
        assert n == 4 and session.execute.await_count == 4
        sql = " ".join(str(c.args[0]) for c in session.execute.await_args_list)
        assert "candles_2025_11" in sql and "candles_2026_02" in sql

    async def test_rejects_unpartitioned_table(self) -> None:
        from unittest.mock import AsyncMock

        import pytest

        with pytest.raises(ValueError):
            await ensure_partitions_covering(AsyncMock(), table="funding_rates", start_ms=0, end_ms=1)