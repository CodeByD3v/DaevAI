"""Unit tests for tools/backfill_history.py's pure logic (kline parsing,
date parsing). The network/DB-driving parts (_backfill_symbol, run) are
exercised live against real Binance testnet per the tool's own
docstring, not here -- consistent with tools/smoke_test_binance.py and
tools/test_dynamic_subscriptions.py both being live-verification
scripts rather than unit-tested end to end."""

from __future__ import annotations

import os
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.backfill_history import (
    RequestBudget,
    ResumeCheckpoint,
    _backfill_symbol,
    _parse_date,
    _parse_klines,
    _parse_mark_price_klines,
    estimate_request_weight,
    expected_bar_count,
    paper_warmup_window,
    plan_missing_ranges,
    profile_timeframe,
    trailing_complete_bars,
)


def test_repair_estimate_is_an_upper_bound_of_full_kline_pages() -> None:
    assert estimate_request_weight(0) == 0
    assert estimate_request_weight(1) == 10
    assert estimate_request_weight(1500) == 10
    assert estimate_request_weight(1501) == 20


def test_request_budget_never_reserves_past_its_limit() -> None:
    budget = RequestBudget(20)
    assert budget.reserve(10)
    assert budget.reserve(10)
    assert not budget.reserve(10)
    assert budget.used == 20 and budget.exhausted


def test_paper_warmup_profile_uses_the_configured_strategy_timeframe_and_120_closed_bars() -> None:
    end = 1_001_234_567
    expected_end = (end // 3_600_000) * 3_600_000
    start, closed_end = paper_warmup_window(end, "1h")
    assert closed_end == expected_end
    assert start == closed_end - 120 * 3_600_000
    start_4h, closed_end_4h = paper_warmup_window(end, "4h")
    assert closed_end_4h == (end // (4 * 3_600_000)) * (4 * 3_600_000)
    assert closed_end_4h - start_4h == 120 * 4 * 3_600_000
    assert profile_timeframe("paper-warmup", None, "4h") == "4h"
    with pytest.raises(ValueError, match="PAPER_TIMEFRAME"):
        profile_timeframe("paper-warmup", "1m", "4h")


def test_paper_warmup_requires_a_trailing_verified_run_not_a_total_count() -> None:
    assert trailing_complete_bars((0, 60_000, 120_000), last_open_ms=120_000, bar_ms=60_000) == 3
    assert trailing_complete_bars((0, 120_000, 180_000), last_open_ms=180_000, bar_ms=60_000) == 2


def test_resume_checkpoint_is_atomic_and_bound_to_a_fixed_window(tmp_path: Path) -> None:
    path = tmp_path / "repair.json"
    signature = {"timeframe": "4h", "start_ms": 1, "end_ms": 2}
    first = ResumeCheckpoint(path, signature)
    assert first.cursor("BTCUSDT", 1) == 1
    first.advance("BTCUSDT", 1, 2)

    resumed = ResumeCheckpoint(path, signature)
    assert resumed.cursor("BTCUSDT", 1) == 2
    assert not path.with_suffix(".json.tmp").exists()
    with pytest.raises(ValueError, match="checkpoint arguments differ"):
        ResumeCheckpoint(path, {"timeframe": "1m", "start_ms": 1, "end_ms": 2})


class TestParseDate:
    def test_parses_date_only_string_as_utc_midnight(self) -> None:
        ms = _parse_date("2026-01-01")
        assert ms == 1767225600000

    def test_parses_full_iso_datetime(self) -> None:
        ms = _parse_date("2026-01-01T12:00:00+00:00")
        assert ms == 1767268800000


class TestParseKlines:
    def _raw_row(self, open_time=0, close_time=3_599_999):
        return [
            open_time, "50000.00", "50100.00", "49900.00", "50050.00",
            "12.5", close_time, "625000.00", 42, "6.0", "300000.00", "0",
        ]

    def test_parses_valid_row_into_candle_closed_event(self) -> None:
        events = _parse_klines("BTCUSDT", "1h", [self._raw_row()])
        assert len(events) == 1
        e = events[0]
        assert e.symbol == "BTCUSDT"
        assert e.timeframe == "1h"
        assert e.open_time_ms == 0
        assert e.open == Decimal("50000.00")
        assert e.close == Decimal("50050.00")
        assert e.quote_volume == Decimal("625000.00")
        assert e.trade_count == 42

    def test_skips_malformed_row_without_raising(self) -> None:
        malformed = ["not", "enough", "fields"]
        events = _parse_klines("BTCUSDT", "1h", [malformed, self._raw_row()])
        assert len(events) == 1  # only the valid row survives

    def test_empty_input_returns_empty_list(self) -> None:
        assert _parse_klines("BTCUSDT", "1h", []) == []


class TestOnlyClosedBarsAreStored:
    def _row(self, open_time, close_time):
        return [open_time, "1", "2", "0.5", "1.5", "3", close_time, "4", 5, "1", "1", "0"]

    def test_the_bar_still_in_progress_is_dropped(self) -> None:
        now = int(time.time() * 1000)
        current_minute = now // 60_000 * 60_000
        closed_open = current_minute - 120_000
        closed = self._row(closed_open, closed_open + 59_999)
        forming = self._row(current_minute, current_minute + 59_999)
        assert [e.open_time_ms for e in _parse_klines("X", "1m", [closed, forming])] == [closed_open]

    def test_same_rule_for_mark_price_klines(self) -> None:
        now = int(time.time() * 1000)
        current_minute = now // 60_000 * 60_000
        closed_open = current_minute - 120_000
        closed = self._row(closed_open, closed_open + 59_999)
        forming = self._row(current_minute, current_minute + 59_999)
        assert [e.open_time_ms for e in _parse_mark_price_klines("X", "1m", [closed, forming])] == [closed_open]


BAR = 60_000


class TestPlanMissingRanges:
    def test_nothing_stored_fetches_the_whole_window(self) -> None:
        assert plan_missing_ranges(None, 1_000_000, 9_000_000, BAR) == [(1_000_000, 9_000_000)]

    def test_history_before_live_data_is_fetched(self) -> None:
        """The case the old resume logic missed: live data already
        stored, history before it still missing."""
        w = plan_missing_ranges((5_000_000, 9_000_000), 1_000_000, 9_060_000, BAR)
        assert (1_000_000, 4_999_999) in w          # front: ends just before the earliest stored bar

    def test_gap_after_the_latest_stored_bar_is_fetched(self) -> None:
        w = plan_missing_ranges((1_000_000, 5_000_000), 1_000_000, 9_000_000, BAR)
        assert w == [(5_060_000, 9_000_000)]

    def test_both_sides_when_stored_data_is_in_the_middle(self) -> None:
        w = plan_missing_ranges((4_000_000, 6_000_000), 1_000_000, 9_000_000, BAR)
        assert w == [(1_000_000, 3_999_999), (6_060_000, 9_000_000)]

    def test_fully_covered_window_plans_nothing(self) -> None:
        assert plan_missing_ranges((1_000_000, 9_000_000), 1_000_000, 9_000_000, BAR) == []

    def test_less_than_one_bar_before_the_earliest_is_not_worth_a_request(self) -> None:
        assert plan_missing_ranges((1_030_000, 9_000_000), 1_000_000, 9_000_000, BAR) == []

    def test_window_entirely_before_stored_data(self) -> None:
        assert plan_missing_ranges((9_000_000, 9_500_000), 1_000_000, 3_000_000, BAR) == [(1_000_000, 3_000_000)]

    def test_window_entirely_after_stored_data(self) -> None:
        assert plan_missing_ranges((1_000_000, 2_000_000), 5_000_000, 7_000_000, BAR) == [(5_000_000, 7_000_000)]

    def test_reversed_window_is_empty(self) -> None:
        assert plan_missing_ranges(None, 9, 1, BAR) == []


class TestExpectedBarCount:
    def test_counts_whole_closed_bars(self) -> None:
        first, last, n = expected_bar_count(0, 10 * BAR, BAR)
        assert (first, last, n) == (0, 9 * BAR, 10)   # the 10th bar closes exactly at the end

    def test_unaligned_start_rounds_up_and_open_bar_is_excluded(self) -> None:
        first, last, n = expected_bar_count(30_000, 5 * BAR + 30_000, BAR)
        assert (first, last, n) == (BAR, 4 * BAR, 4)

    def test_window_shorter_than_a_bar_expects_nothing(self) -> None:
        assert expected_bar_count(10, 20, BAR)[2] == 0


async def test_repository_range_and_count_helpers() -> None:
    from decimal import Decimal as D

    from sqlalchemy import insert
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from core.database import Base
    from storage import repository
    from storage.models import CandleRecord

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        assert await repository.get_candle_time_range(session, symbol="A", timeframe="1m") is None
        for t in (1000, 2000, 3000):
            await session.execute(insert(CandleRecord).values(
                symbol="A", timeframe="1m", open_time_ms=t, open=D(1), high=D(1), low=D(1), close=D(1),
                volume=D(1), quote_volume=D(1), trade_count=1,
            ))
        assert await repository.get_candle_time_range(session, symbol="A", timeframe="1m") == (1000, 3000)
        assert await repository.get_candle_time_range(session, symbol="A", timeframe="5m") is None
        assert await repository.count_candles_between(
            session, symbol="A", timeframe="1m", start_ms=1000, end_ms=2000) == 2
    await engine.dispose()


@pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 to run against your real Postgres",
)
class TestBackfillAgainstRealPostgres:
    """Fake Binance, real Postgres. Writes (and then deletes) rows for the
    symbol ZZBACKFILL only."""

    class _FakeBinance:
        """Serves 1m klines for [startTime, endTime]; the bar open at
        ``forming_open`` is reported as still in progress."""

        def __init__(self, forming_open: int) -> None:
            self.forming_open = forming_open
            self.calls: list[tuple[int, int]] = []

        async def get(self, path, params, weight):
            lo, hi = params["startTime"], params["endTime"]
            self.calls.append((lo, hi))
            first = -(-lo // BAR) * BAR
            rows = []
            t = first
            while t <= hi and len(rows) < params["limit"]:
                close = t + BAR - 1
                if t == self.forming_open:
                    close = t + BAR + 10_000_000  # in the future => still forming
                rows.append([t, "10", "11", "9", "10.5", "2", close, "20", 3, "1", "1", "0"])
                t += BAR
            return rows

    async def test_history_before_live_data_is_filled_and_the_open_bar_skipped(self) -> None:
        from sqlalchemy import text

        from core.config import get_config
        from core.database import Database
        from storage import repository
        from storage.partitions import ensure_partitions_covering

        now = int(time.time() * 1000)
        newest_closed = (now // BAR) * BAR - BAR
        live_first = newest_closed - 4 * BAR            # "live collector" stored the last 5 closed bars
        window_start = newest_closed - 24 * BAR         # we ask for 25 closed bars
        forming_open = (now // BAR) * BAR               # the bar in progress right now

        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                await ensure_partitions_covering(
                    session, table="candles", start_ms=window_start, end_ms=now + BAR,
                )
            fake = self._FakeBinance(forming_open)

            # 1. simulate live data already present
            await _backfill_symbol(fake, db, symbol="ZZBACKFILL", timeframe="1m",  # type: ignore[arg-type]
                                   start_ms=live_first, end_ms=now)
            async with db.session() as session:
                stored = await repository.get_candle_time_range(session, symbol="ZZBACKFILL", timeframe="1m")
            assert stored == (live_first, newest_closed)    # open bar not stored

            # 2. plan + fetch history: only the missing front stretch is requested
            windows = plan_missing_ranges(stored, window_start, now, BAR)
            assert windows[0] == (window_start, live_first - 1)
            fake.calls.clear()
            for lo, hi in windows:
                await _backfill_symbol(fake, db, symbol="ZZBACKFILL", timeframe="1m", start_ms=lo, end_ms=hi)  # type: ignore[arg-type]
            assert all(hi < live_first or lo > newest_closed for lo, hi in fake.calls)

            first_bar, last_bar, expected = expected_bar_count(window_start, now, BAR)
            async with db.session() as session:
                have = await repository.count_candles_between(
                    session, symbol="ZZBACKFILL", timeframe="1m", start_ms=first_bar, end_ms=last_bar)
            assert have == expected == 25
        finally:
            async with db.session() as session:
                await session.execute(text("DELETE FROM candles WHERE symbol = 'ZZBACKFILL'"))
            await db.stop()
