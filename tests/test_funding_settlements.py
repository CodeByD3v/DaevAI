"""P0-C: settled funding history -- parsing, paging, rate budget, merge with snapshots, replay charges."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtest.engine import Backtester
from backtest.funding import FundingSchedule, merge_settlements
from strategy.base import Bar
from tests.test_backtest_engine import H, Scripted, cfg, long_intent, short_intent
from tools import backfill_funding as bf

START = 1_700_000_000_000 // (8 * H) * (8 * H)


def item(symbol: str, t: int, rate: str = "0.0001", **extra: Any) -> dict[str, Any]:
    return {"symbol": symbol, "fundingTime": t, "fundingRate": rate, "markPrice": "100.5", **extra}


def server(symbol: str, times: list[int], *, specials: set[int] | None = None):
    """A fake /fundingRate honouring startTime/endTime (inclusive), ascending order and limit."""
    calls: list[dict[str, Any]] = []

    async def get(path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        assert path == bf.FUNDING_PATH
        calls.append(dict(params))
        picked = [t for t in times if params["startTime"] <= t <= params["endTime"]][: params["limit"]]
        return [
            item(symbol, t, **({"rateType": "Special"} if specials and t in specials else {})) for t in picked
        ]

    return get, calls


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


# ── parsing ────────────────────────────────────────────────────────────────


def test_parse_rows_keeps_regular_counts_special_and_rejects_malformed():
    raw = [
        item("AAAUSDT", 1000, "-0.00012345"),
        item("AAAUSDT", 2000, "0.0003", rateType="Special"),
        item("AAAUSDT", 3000, "NaN"),
        item("AAAUSDT", 4000, "inf"),
        item("AAAUSDT", 5000, "1.5"),            # not a plausible rate; column is NUMERIC(12,10)
        item("BBBUSDT", 6000),                    # wrong symbol
        {"symbol": "AAAUSDT", "fundingTime": "x", "fundingRate": "0.1"},
        {"symbol": "AAAUSDT", "fundingRate": "0.1"},
        {"symbol": "AAAUSDT", "fundingTime": 7000, "fundingRate": "0.0002"},   # no mark, no rateType
    ]
    rows, special, rejected = bf.parse_rows("AAAUSDT", raw, 99)
    assert [r["settlement_ms"] for r in rows] == [1000, 7000]
    assert str(rows[0]["rate"]) == "-0.00012345" and rows[1]["mark_price"] is None
    assert (special, rejected) == (1, 6)
    assert all(r["source"] == bf.SOURCE and r["observed_ms"] == 99 for r in rows)
    with pytest.raises(Exception, match="not a list"):
        bf.parse_rows("AAAUSDT", {"code": -1}, 0)


# ── rate budget ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_request_window_never_exceeds_its_cap():
    clock = Clock()
    window = bf.RequestWindow(5, 300.0, clock=clock, sleep=clock.sleep)
    stamps = []
    for _ in range(23):
        await window.acquire()
        stamps.append(clock.now)
    assert window.used == 23
    for i, t in enumerate(stamps):
        assert sum(1 for s in stamps[: i + 1] if t - s < 300.0) <= 5
    assert clock.now >= 3 * 300.0  # 23 requests at 5 per 300 s need at least 3 full windows
    with pytest.raises(ValueError):
        bf.RequestWindow(501)
    with pytest.raises(ValueError):
        bf.RequestWindow(0)


def test_estimate_is_bounded_by_interval():
    low, high = bf.estimate_requests(819, 365)
    assert 819 * 6 <= low <= 819 * 7 and high > low
    assert high <= 819 * 45  # 1 h funding for a year at 200 rows per page


# ── paging ─────────────────────────────────────────────────────────────────


async def _run(get, start, end, *, write=None, limit=bf.PAGE_LIMIT, **kw):
    clock = Clock()
    window = bf.RequestWindow(500, clock=clock, sleep=clock.sleep)
    return await bf.backfill_symbol(
        get, "AAAUSDT", start, end, window, write=write, now_ms=lambda: 5, limit=limit, **kw,
    )


@pytest.mark.parametrize("interval_h", [1, 4, 8])
@pytest.mark.asyncio
async def test_paging_covers_every_settlement_for_variable_intervals(interval_h):
    times = [START + i * interval_h * H for i in range(520)]
    get, calls = server("AAAUSDT", times)
    stored: list[int] = []

    async def write(rows):
        stored.extend(int(r["settlement_ms"]) for r in rows)

    report = await _run(get, times[0], times[-1], write=write)
    assert stored == times and report.rows == 520 and report.error == ""
    assert all(c["limit"] == bf.PAGE_LIMIT for c in calls)
    assert len(calls) == 3  # 200 + 200 + 120 (the short page ends the loop)
    assert calls[1]["startTime"] == times[199] + 1 and calls[2]["startTime"] == times[399] + 1


@pytest.mark.asyncio
async def test_boundaries_are_inclusive_and_a_full_final_page_is_followed_by_an_empty_one():
    times = [START + i * 8 * H for i in range(200)]
    get, calls = server("AAAUSDT", times)
    report = await _run(get, times[0], times[-1])
    assert report.rows == 200 and report.first_ms == times[0] and report.last_ms == times[-1]
    assert len(calls) == 1 or calls[-1]["startTime"] > times[-1]
    # the end boundary itself is included, one millisecond earlier excludes it
    report2 = await _run(get, times[0], times[-1] - 1)
    assert report2.rows == 199


@pytest.mark.asyncio
async def test_special_rates_are_counted_not_stored_and_the_cursor_still_advances():
    times = [START + i * 8 * H for i in range(5)]
    get, _ = server("AAAUSDT", times, specials={times[2]})
    stored: list[int] = []

    async def write(rows):
        stored.extend(int(r["settlement_ms"]) for r in rows)

    report = await _run(get, times[0], times[-1], write=write)
    assert stored == [times[0], times[1], times[3], times[4]]
    assert report.special_skipped == 1 and report.rows == 4


@pytest.mark.asyncio
async def test_dry_run_writes_nothing_and_reports_range():
    times = [START + i * 8 * H for i in range(10)]
    get, _ = server("AAAUSDT", times)
    report = await _run(get, times[0], times[-1], write=None)
    assert report.rows == 10 and report.first_ms == times[0] and report.last_ms == times[-1]


@pytest.mark.asyncio
async def test_a_page_that_does_not_advance_stops_instead_of_looping():
    async def stuck(path, params):
        return [item("AAAUSDT", 1000)] * params["limit"]  # always the same time, always full

    report = await _run(stuck, 5000, 10_000_000, limit=3)
    assert report.error == "page did not advance"


@pytest.mark.asyncio
async def test_request_cap_stops_resumably():
    times = [START + i * H for i in range(1000)]
    get, calls = server("AAAUSDT", times)
    counter = [0]
    report = await _run(get, times[0], times[-1], max_requests=2, request_counter=counter)
    assert report.error == "request cap reached" and len(calls) == 2 and report.rows == 400


@pytest.mark.asyncio
async def test_rate_limit_error_propagates():
    from core.exceptions import RateLimitError

    async def limited(path, params):
        raise RateLimitError("status 429")

    with pytest.raises(RateLimitError):
        await _run(limited, 0, 10)


@pytest.mark.asyncio
async def test_limit_above_200_is_refused():
    get, _ = server("AAAUSDT", [])
    with pytest.raises(ValueError):
        await _run(get, 0, 10, limit=1000)


# ── merge with snapshots, replay ───────────────────────────────────────────


def test_exact_settlements_win_over_snapshot_derived_and_jitter_does_not_double_count():
    exact = {"AAAUSDT": [(8 * H + 5, 0.001), (16 * H + 3, 0.002)]}
    snapshots = {"AAAUSDT": [(8 * H, 0.0001), (16 * H, 0.0001), (24 * H, 0.0003)]}
    merged = merge_settlements(exact, snapshots)["AAAUSDT"]
    assert merged == [(8 * H, 0.001), (16 * H, 0.002), (24 * H, 0.0003)]  # jitter rounded, no duplicates
    assert merge_settlements({}, snapshots)["AAAUSDT"] == sorted(snapshots["AAAUSDT"])
    assert merge_settlements(exact, {})["AAAUSDT"] == [(8 * H, 0.001), (16 * H, 0.002)]


def test_schedule_does_not_add_an_assumed_settlement_next_to_a_jittered_stored_one():
    schedule = FundingSchedule(0.0001, 8 * H, {"AAAUSDT": [(8 * H + 5, 0.001)]})
    got = schedule.settlements("AAAUSDT", 0, 9 * H)
    assert got == [(8 * H + 5, 0.001, True)]


def test_four_hour_symbol_charges_each_stored_settlement_once():
    stored = {"AAAUSDT": [(4 * H * i, 0.0005) for i in range(1, 7)]}
    got = FundingSchedule(0.0001, 8 * H, stored).settlements("AAAUSDT", 0, 24 * H)
    assert [(t, s) for t, _, s in got] == [(4 * H * i, True) for i in range(1, 7)]


def _flat_bars(n=6):
    start = 7 * H + 1
    return [Bar(start - 2 * H + i * H, 100, 100, 100, 100, 1.0) for i in range(n)]


@pytest.mark.parametrize(("intent", "sign"), [(long_intent(stop=90, target=1_000.0), 1), (short_intent(stop=110, target=1.0), -1)])
def test_replay_charges_actual_rates_with_sign_and_separate_amounts(intent, sign):
    bars = _flat_bars()

    class S(Scripted):
        def on_bar(self, symbol, b):
            return self.script.get((symbol, (b.open_time_ms - bars[0].open_time_ms) // H))

    stored = {"AAAUSDT": [(8 * H + 5, 0.001)]}  # jittered
    result = Backtester(cfg(assumed_funding_8h=0.0001), S({("AAAUSDT", 0): intent}),
                        FundingSchedule(0.0001, 8 * H, stored)).run({"AAAUSDT": bars})
    t = result.trades[0]
    assert result.funding_actual == 1
    assert result.funding_actual_amount == pytest.approx(sign * 0.001 * t.quantity * 100)
    assert t.funding == pytest.approx(result.funding_actual_amount + result.funding_assumed_amount)


# ── PostgreSQL ─────────────────────────────────────────────────────────────

_DB = os.getenv("DAEVAI_RUN_DB_TESTS") == "1"


@pytest.mark.skipif(not _DB, reason="opt-in PostgreSQL integration (DAEVAI_RUN_DB_TESTS=1 at head c5d9a3e7f128)")
@pytest.mark.asyncio
async def test_postgres_idempotent_import_resume_and_loader_preference():
    from decimal import Decimal

    from sqlalchemy import delete, text

    from backtest.data import load_funding
    from core.config import get_config
    from core.database import Database
    from storage import repository
    from storage.models import FundingRateRecord, FundingSettlementRecord

    sym = "FUNDT" + uuid4().hex[:8].upper()
    db = Database(get_config().resolved_database_url)
    await db.start()
    t0 = START
    try:
        async with db.session() as session:
            version = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        assert version == "c5d9a3e7f128", f"database is at {version}, not the P0-C head"
        times = [t0 + i * 8 * H for i in range(6)]
        get, _ = server(sym, times)

        async def write(rows):
            async with db.session() as session:
                await repository.upsert_funding_settlements(session, rows)

        clock = Clock()
        window = bf.RequestWindow(500, clock=clock, sleep=clock.sleep)
        first = await bf.backfill_symbol(get, sym, times[0], times[2], window, write=write, now_ms=lambda: 5)
        async with db.session() as session:
            latest = await repository.latest_funding_settlement_ms(session, sym)
        assert first.rows == 3 and latest == times[2]
        # resume after the newest stored row, and re-importing the whole range changes nothing
        second = await bf.backfill_symbol(get, sym, latest + 1, times[-1], window, write=write, now_ms=lambda: 5)
        again = await bf.backfill_symbol(get, sym, times[0], times[-1], window, write=write, now_ms=lambda: 5)
        assert second.rows == 3 and again.rows == 6
        async with db.session() as session:
            rows = (await session.execute(
                text("SELECT count(*) FROM funding_settlements WHERE symbol = :s"), {"s": sym})).scalar_one()
        assert rows == 6

        # snapshots disagree with the exact history for one settlement: exact wins, others kept
        async with db.session() as session:
            session.add(FundingRateRecord(
                symbol=sym, funding_time_ms=times[1], funding_rate=Decimal("0.0009"), next_funding_time_ms=times[1]))
            session.add(FundingRateRecord(
                symbol=sym, funding_time_ms=times[5] + 16 * H, funding_rate=Decimal("0.0007"),
                next_funding_time_ms=times[5] + 16 * H))
        loaded = (await load_funding(db, [sym], times[0], times[5] + 16 * H))[sym]
        by_time = dict(loaded)
        # the snapshot at times[1] says 0.0009 settled at times[0]; the exact rate (0.0001) wins
        assert by_time[times[0]] == pytest.approx(0.0001)
        assert by_time[times[5] + 8 * H] == pytest.approx(0.0007)       # snapshot-only settlement is kept
        assert len(loaded) == 7                                          # six exact + one snapshot-only
    finally:
        async with db.session() as session:
            await session.execute(delete(FundingSettlementRecord).where(FundingSettlementRecord.symbol == sym))
            await session.execute(delete(FundingRateRecord).where(FundingRateRecord.symbol == sym))
        await db.stop()


def test_migration_is_additive_and_refuses_to_drop_history():
    sql = (Path(__file__).resolve().parents[1] / "storage/migrations/versions/c5d9a3e7f128_add_funding_settlements.py"
           ).read_text(encoding="utf-8")
    assert 'down_revision: str | Sequence[str] | None = "f4a1c9d2e730"' in sql
    assert "PRIMARY KEY (symbol, settlement_ms)" in sql and "funding_rates" not in sql.split("def upgrade")[1].split("def downgrade")[0]
    assert "no data is deleted automatically" in sql
    assert asyncio.iscoroutinefunction(bf.run)
