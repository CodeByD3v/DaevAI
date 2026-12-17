"""P0-C: settled funding -- replay semantics, provenance, coverage, loader, backfill tool, storage."""

from __future__ import annotations

import asyncio
import os
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtest.data import FundingDataError, load_funding_history
from backtest.engine import Backtester
from backtest.funding import (
    SETTLEMENT_MATCH_MS,
    FundingSchedule,
    PriceSource,
    RateSource,
    Settlement,
    analyse_gaps,
    merge_settlements,
)
from core.exceptions import RateLimitError
from tests.test_backtest_engine import H, Scripted, cfg, flat, long_intent, short_intent
from tools import backfill_funding as bf

NOW = 1_800_000_000_000
START = (NOW - 200 * 24 * H) // (8 * H) * (8 * H)
MAIN = "binance_fundingRate:mainnet"
EX = RateSource.EXACT_SETTLEMENT


def item(symbol: str, t: int, rate: str = "0.0001", **extra: Any) -> dict[str, Any]:
    return {"symbol": symbol, "fundingTime": t, "fundingRate": rate, "markPrice": "100.5", **extra}


def server(symbol: str, times: list[int], *, specials: set[int] | None = None):
    calls: list[dict[str, Any]] = []

    async def get(path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        assert path == bf.FUNDING_PATH
        calls.append(dict(params))
        picked = [t for t in times if params["startTime"] <= t <= params["endTime"]][: params["limit"]]
        return [item(symbol, t, **({"rateType": "Special"} if specials and t in specials else {})) for t in picked]

    return get, calls


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


async def _range(get, start, end, *, write=None, limit=bf.PAGE_LIMIT, symbol="AAAUSDT", **kw):
    clock = Clock()
    window = bf.RequestWindow(500, clock=clock, sleep=clock.sleep)
    report = bf.SymbolReport(symbol)
    await bf.backfill_range(get, report, start, end, window, source=MAIN, write=write, now_ms=lambda: NOW,
                            limit=limit, **kw)
    return report


# ── C-R01 / C-R02: replay charge, provenance, boundaries ───────────────────


def _bars(n=12, price=100.0):
    return [flat(i, price) for i in range(n)]


def _run(intent, settlements, *, strict=False, bars=None, **cfg_kw):
    result = Backtester(
        cfg(**cfg_kw, **({"funding_mode": "strict"} if strict else {})), Scripted({("AAAUSDT", 0): intent}),
        FundingSchedule(0.0001, 8 * H, {"AAAUSDT": settlements}, strict=strict),
    ).run({"AAAUSDT": bars or _bars()})
    return result


@pytest.mark.parametrize(
    ("intent", "side"),
    [(long_intent(stop=50, target=1_000.0), 1), (short_intent(stop=150, target=1.0), -1)],
)
@pytest.mark.parametrize("rate", [0.001, -0.002])
def test_charge_is_side_times_rate_times_quantity_times_settlement_mark(intent, side, rate):
    result = _run(intent, [Settlement(8 * H + 5, rate, EX, 120.0)])
    t = result.trades[0]
    expected = side * rate * t.quantity * 120.0          # the settlement mark, not the bar close (100)
    assert result.funding_amounts[EX.value] == pytest.approx(expected)
    assert result.funding_price_counts[PriceSource.SETTLEMENT_MARK.value] == 1
    assert result.funding_price_amounts[PriceSource.SETTLEMENT_MARK.value] == pytest.approx(expected)
    assert t.funding == pytest.approx(expected)
    assert result.funding_counts[EX.value] == 1


def test_missing_mark_price_uses_bar_close_and_is_labelled_estimated():
    result = _run(long_intent(stop=50, target=1_000.0), [Settlement(8 * H, 0.001, EX, None)])
    t = result.trades[0]
    assert result.funding_price_counts[PriceSource.ESTIMATED_BAR_CLOSE.value] == 1
    assert result.funding_price_counts[PriceSource.SETTLEMENT_MARK.value] == 0
    assert t.funding == pytest.approx(0.001 * t.quantity * 100.0)


def test_interval_change_each_stored_settlement_charged_once_and_none_assumed():
    stored = [Settlement(8 * H, 0.0005, EX, 100.0), Settlement(12 * H, 0.0004, EX, 100.0)]
    result = _run(long_intent(stop=50, target=1_000.0), stored, bars=_bars(14))
    assert result.funding_counts[EX.value] == 2
    assert result.funding_counts[RateSource.ASSUMED.value] == 0


def test_gap_open_exit_is_not_charged_for_a_settlement_after_the_exit_but_one_before_it_is():
    bars = _bars(12)
    for i in range(7, 12):
        bars[i] = type(bars[i])(bars[i].open_time_ms, 40.0, 40.0, 40.0, 40.0, 1000.0)
    stored = [Settlement(7 * H, 0.001, EX, 100.0), Settlement(8 * H, 0.001, EX, 40.0)]
    result = _run(long_intent(stop=90, target=1_000.0), stored, bars=bars)
    t = result.trades[0]
    assert t.exit_price == 40.0                                # gap exit at the open of bar 7
    assert result.funding_counts[EX.value] == 1                # only 7H, which precedes the exit open
    assert t.funding == pytest.approx(0.001 * t.quantity * 100.0)


def test_events_use_raw_timestamps_with_exclusive_start_and_inclusive_end():
    s = FundingSchedule(0.0001, 8 * H, {"AAAUSDT": [Settlement(8 * H + 5, 0.001, EX, 1.0)]}, strict=True)
    assert [e.time_ms for e in s.events("AAAUSDT", 8 * H, 9 * H)] == [8 * H + 5]
    assert s.events("AAAUSDT", 8 * H + 5, 9 * H) == []
    assert [e.time_ms for e in s.events("AAAUSDT", 0, 8 * H + 5)] == [8 * H + 5]
    assert s.events("AAAUSDT", 0, 8 * H + 4) == []


def test_exact_wins_over_snapshot_and_raw_times_are_kept():
    exact = {"AAAUSDT": [(8 * H + 5, 0.001, 99.0), (16 * H + 3, 0.002, None)]}
    snapshots = {"AAAUSDT": [(8 * H, 0.0001), (16 * H, 0.0001), (24 * H, 0.0003)]}
    merged = merge_settlements(exact, snapshots)["AAAUSDT"]
    assert [(m.time_ms, m.rate, m.source) for m in merged] == [
        (8 * H + 5, 0.001, EX), (16 * H + 3, 0.002, EX), (24 * H, 0.0003, RateSource.SNAPSHOT_DERIVED),
    ]
    assert merged[0].mark_price == 99.0 and merged[2].mark_price is None
    far = merge_settlements({"A": [(0, 0.1, None)]}, {"A": [(SETTLEMENT_MATCH_MS + 1, 0.2)]})["A"]
    assert len(far) == 2


def test_compat_adds_assumed_grid_but_not_next_to_a_stored_settlement():
    s = FundingSchedule(0.0001, 8 * H, {"AAAUSDT": [Settlement(8 * H + 5, 0.001, EX, 1.0)]})
    got = [(e.time_ms, e.source) for e in s.events("AAAUSDT", 0, 17 * H)]
    assert got == [(8 * H + 5, EX), (16 * H, RateSource.ASSUMED)]


def test_accounting_reconciles_trade_funding_with_provenance():
    stored = [Settlement(8 * H, 0.001, EX, 110.0), Settlement(16 * H, 0.002, RateSource.SNAPSHOT_DERIVED, None)]
    result = _run(long_intent(stop=50, target=1_000.0), stored, bars=_bars(20), assumed_funding_8h=0.0001)
    total = sum(t.funding for t in result.trades)
    assert total == pytest.approx(sum(result.funding_amounts.values()))
    assert total == pytest.approx(sum(result.funding_price_amounts.values()))
    assert sum(result.funding_counts.values()) == sum(result.funding_price_counts.values())
    assert result.funding_counts[EX.value] == 1 and result.funding_counts[RateSource.SNAPSHOT_DERIVED.value] == 1


# ── C-R03: coverage ────────────────────────────────────────────────────────


def _exact(times):
    return {"AAAUSDT": [Settlement(t, 0.0001, EX, 1.0) for t in times]}


def test_coverage_supported_for_complete_history():
    s = FundingSchedule(0.0, 8 * H, _exact([8 * H * i for i in range(1, 10)]), strict=True)
    assert s.coverage("AAAUSDT", 16 * H + 1, 60 * H).supported


def test_coverage_known_missing_is_distinct_from_ambiguous_and_unknown():
    times = [8 * H * i for i in range(1, 10)]
    known = FundingSchedule(0.0, 8 * H, _exact([t for t in times if t != 40 * H]), strict=True)
    rep = known.coverage("AAAUSDT", 9 * H, 70 * H)
    assert rep.known_missing == (40 * H,) and not rep.supported and not rep.ambiguous
    lead = FundingSchedule(0.0, 8 * H, _exact(times), strict=True).coverage("AAAUSDT", -100 * H, 50 * H)
    assert lead.unknown_leading is not None and not lead.supported
    trail = FundingSchedule(0.0, 8 * H, _exact(times), strict=True).coverage("AAAUSDT", 9 * H, 200 * H)
    assert trail.unknown_trailing is not None and not trail.supported
    one = FundingSchedule(0.0, 8 * H, _exact([8 * H]), strict=True).coverage("AAAUSDT", 0, 9 * H)
    assert one.insufficient_evidence and not one.supported


def test_gap_analysis_requires_matching_neighbouring_intervals():
    missing, ambiguous = analyse_gaps([0, 8 * H, 16 * H, 32 * H, 40 * H, 48 * H])
    assert [m[0] for m in missing] == [24 * H] and not ambiguous
    missing, ambiguous = analyse_gaps([0, 8 * H, 16 * H, 32 * H, 36 * H, 40 * H])
    assert not missing and ambiguous


def test_strict_excludes_unsupported_symbol_compat_trades_with_assumed_rates():
    stored = [Settlement(8 * H, 0.001, EX, 100.0)]
    strict = _run(long_intent(stop=50, target=1_000.0), stored, strict=True, bars=_bars(20))
    assert "AAAUSDT" in strict.funding_excluded and not strict.trades
    assert strict.funding_coverage["AAAUSDT"]["supported"] is False
    compat = _run(long_intent(stop=50, target=1_000.0), stored, bars=_bars(20))
    assert compat.trades and compat.funding_counts[RateSource.ASSUMED.value] >= 1
    assert not compat.funding_excluded


# ── loader: failures are not hidden ────────────────────────────────────────


class _FakeDb:
    def __init__(self, fail_on_settlements: Exception | None = None, rows=()):
        self.fail, self.rows = fail_on_settlements, list(rows)

    @asynccontextmanager
    async def session(self):
        outer = self

        class Session:
            async def execute(self, stmt, params=None):
                if "funding_settlements" in str(stmt):
                    if outer.fail is not None:
                        raise outer.fail
                    return SimpleNamespace(all=lambda: outer.rows)
                return SimpleNamespace(all=list)

        yield Session()


def _missing_table_error():
    exc = Exception('relation "funding_settlements" does not exist')
    exc.orig = SimpleNamespace(sqlstate="42P01", __cause__=None)  # type: ignore[attr-defined]
    return exc


@pytest.mark.asyncio
async def test_loader_raises_on_missing_table_unless_fallback_is_explicit():
    with pytest.raises(FundingDataError):
        await load_funding_history(_FakeDb(_missing_table_error()), ["AAAUSDT"], 0, 10 * H)
    result = await load_funding_history(
        _FakeDb(_missing_table_error()), ["AAAUSDT"], 0, 10 * H, allow_snapshot_fallback=True)
    assert result.settlement_table_missing is True


@pytest.mark.asyncio
async def test_loader_propagates_unexpected_errors_even_with_fallback_allowed():
    for exc in (RuntimeError("connection lost"), Exception('relation "other" does not exist')):
        with pytest.raises(type(exc)):
            await load_funding_history(_FakeDb(exc), ["AAAUSDT"], 0, 10 * H, allow_snapshot_fallback=True)


@pytest.mark.asyncio
async def test_loader_returns_exact_rows_with_mark():
    db = _FakeDb(rows=[("AAAUSDT", 8 * H + 7, Decimal("0.0003"), Decimal("101.5"))])
    got = await load_funding_history(db, ["AAAUSDT"], 0, 10 * H)
    s = got.settlements["AAAUSDT"][0]
    assert (s.time_ms, s.rate, s.mark_price, s.source) == (8 * H + 7, 0.0003, 101.5, EX)
    assert got.settlement_table_missing is False


# ── C-R04: page validation ─────────────────────────────────────────────────


def _check(raw, **kw):
    base = {"request_start_ms": 0, "request_end_ms": 100 * H, "now_ms": NOW, "observed_ms": NOW, "source": MAIN}
    base.update(kw)
    return bf.check_page("AAAUSDT", raw, **base)


def test_valid_page_is_accepted_special_counted_not_stored():
    c = _check([item("AAAUSDT", H), item("AAAUSDT", 2 * H, rateType="Special"), item("AAAUSDT", 3 * H, "-0.0002")])
    assert [r["settlement_ms"] for r in c.rows] == [H, 3 * H] and c.special == 1 and not c.rejected
    assert c.verified_through_ms == 3 * H and c.rows[1]["rate"] == Decimal("-0.0002")


@pytest.mark.parametrize(
    "bad",
    [
        {**item("AAAUSDT", 2 * H), "symbol": "BBBUSDT"},
        {**item("AAAUSDT", 2 * H), "fundingRate": "nan"},
        {**item("AAAUSDT", 2 * H), "fundingRate": "abc"},
        {**item("AAAUSDT", 2 * H), "fundingRate": "5"},
        {**item("AAAUSDT", 2 * H), "markPrice": "-1"},
        {**item("AAAUSDT", 2 * H), "fundingTime": "x"},
        {**item("AAAUSDT", 2 * H), "fundingTime": True},
        item("AAAUSDT", NOW + 10 * H),
        "junk",
        {"symbol": "AAAUSDT"},
    ],
)
def test_bad_row_stops_the_page_and_earlier_rows_are_the_verified_prefix(bad):
    c = _check([item("AAAUSDT", H), bad, item("AAAUSDT", 3 * H)], request_end_ms=NOW + 20 * H)
    assert [r["settlement_ms"] for r in c.rows] == [H]
    assert c.rejected and c.verified_through_ms == H


def test_out_of_range_row_rejected():
    c = _check([item("AAAUSDT", H), item("AAAUSDT", 101 * H)])
    assert c.rejected and [r["settlement_ms"] for r in c.rows] == [H]


def test_any_duplicate_fundingtime_is_rejected():
    ok = _check([item("AAAUSDT", H), item("AAAUSDT", H)])        # even an identical repeat is not trusted
    assert ok.rejected and len(ok.rows) == 1
    bad = _check([item("AAAUSDT", H), item("AAAUSDT", H, "0.0009"), item("AAAUSDT", 2 * H)])
    assert bad.rejected and bad.rows == [] and [x for x, _ in bad.conflict_times] == [H]   # neither value is trusted
    assert _check([item("AAAUSDT", 2 * H), item("AAAUSDT", H)]).rejected


def test_non_list_and_oversized_reply_rejected():
    assert _check({"code": -1}).rejected
    assert _check([item("AAAUSDT", H)] * 5, limit=3).rejected


@pytest.mark.asyncio
async def test_rejected_page_does_not_advance_cursor_and_symbol_is_incomplete():
    calls: list[dict[str, Any]] = []

    async def get(path, params):
        calls.append(dict(params))
        page = [item("AAAUSDT", params["startTime"] + i * H) for i in range(3)]
        page[2] = {**page[2], "fundingRate": "oops"}
        return page

    stored: list[int] = []

    async def write(rows):
        stored.extend(r["settlement_ms"] for r in rows)
        return bf.repository.FundingStoreResult(len(rows), 0, ())

    rep = await _range(get, 10 * H, 50 * H, write=write, limit=3)
    assert len(calls) == 1 and stored == [10 * H, 11 * H]
    assert not rep.complete and rep.rejected and rep.needs_review


@pytest.mark.asyncio
async def test_interrupted_run_resumes_without_gaps_or_duplicates():
    times = [START + i * 8 * H for i in range(500)]
    get, calls = server("AAAUSDT", times)
    db: dict[int, Any] = {}

    async def write(rows):
        for r in rows:
            db.setdefault(r["settlement_ms"], r)
        return bf.repository.FundingStoreResult(len(rows), 0, ())

    counter = [0]
    first = await _range(get, times[0], times[-1], write=write, request_counter=counter, max_requests=1)
    assert not first.complete and first.error == "request cap reached" and len(db) == 200 and counter[0] == 1
    second = await _range(get, max(db) + 1, times[-1], write=write)
    assert second.complete and sorted(db) == times and calls[1]["startTime"] == times[199] + 1


@pytest.mark.asyncio
async def test_paging_inclusive_boundaries_and_full_final_page():
    times = [START + i * 8 * H for i in range(400)]
    get, calls = server("AAAUSDT", times)
    rep = await _range(get, times[0], times[-1])
    assert rep.rows == 400 and rep.complete and len(calls) == 2     # cursor passes the end: no empty probe
    exact = [START + i * 8 * H for i in range(200)]
    get2, calls2 = server("AAAUSDT", exact)
    rep2 = await _range(get2, exact[0], exact[-1])
    assert rep2.rows == 200 and len(calls2) == 1 and rep2.complete
    get3, calls3 = server("AAAUSDT", exact)
    rep3 = await _range(get3, exact[0], exact[-1] + 8 * H)       # range extends past the last row: one more page
    assert rep3.rows == 200 and len(calls3) == 2 and rep3.complete
    with pytest.raises(ValueError):
        await _range(get2, 0, 10, limit=1000)


@pytest.mark.asyncio
async def test_special_rates_counted_not_stored_and_dry_run_writes_nothing():
    times = [START + i * 8 * H for i in range(5)]
    get, _ = server("AAAUSDT", times, specials={times[2]})
    written: list[Any] = []

    async def write(rows):
        written.extend(rows)
        return bf.repository.FundingStoreResult(len(rows), 0, ())

    rep = await _range(get, times[0], times[-1], write=write)
    assert rep.special_skipped == 1 and len(written) == 4 and rep.needs_review
    dry = await _range(get, times[0], times[-1], write=None)
    assert dry.rows == 4 and dry.stored == 0


@pytest.mark.asyncio
async def test_non_advancing_full_page_stops():
    async def get(path, params):
        return [item("AAAUSDT", params["startTime"])] * 2

    rep = await _range(get, 5 * H, 50 * H, limit=2)
    assert rep.complete is False and rep.requests == 1


# ── C-R05: rate budget with the real client ────────────────────────────────


@pytest.mark.asyncio
async def test_request_window_never_exceeds_its_cap_and_validates_bounds():
    clock = Clock()
    window = bf.RequestWindow(3, 300.0, clock=clock, sleep=clock.sleep)
    for _ in range(3):
        await window.acquire()
    assert clock.now == 0
    await window.acquire()
    assert clock.now >= 300.0 and window.used == 4
    with pytest.raises(ValueError):
        bf.RequestWindow(501)
    with pytest.raises(ValueError):
        bf.RequestWindow(0)


async def _serve_429(retry_after="0"):
    from aiohttp import web

    hits: list[str] = []

    async def handler(request):
        hits.append(request.path)
        return web.Response(status=429, headers={"Retry-After": retry_after}, text="{}")

    app = web.Application()
    app.router.add_get("/fapi/v1/fundingRate", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    return runner, hits, port


async def _client(port, **kw):
    import aiohttp

    from market.rest_client import BinanceRestClient

    client = BinanceRestClient("k", testnet=False, base_backoff_s=0.0, **kw)
    client._session = aiohttp.ClientSession(base_url=f"http://127.0.0.1:{port}")
    return client


@pytest.mark.asyncio
async def test_backfill_client_makes_exactly_one_physical_request_on_429():
    runner, hits, port = await _serve_429()
    client = await _client(port, max_retries=0)
    try:
        counter = [0]
        with pytest.raises(RateLimitError):
            await _range(client.get, START, START + 10 * H, request_counter=counter)
        assert len(hits) == 1 and counter[0] == 1
    finally:
        await client.stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_default_client_retries_so_it_is_not_used_for_backfill():
    runner, hits, port = await _serve_429()
    client = await _client(port)
    try:
        with pytest.raises(RateLimitError):
            await client.get(bf.FUNDING_PATH, {"symbol": "AAAUSDT", "limit": 200})
        assert len(hits) == 4
    finally:
        await client.stop()
        await runner.cleanup()


def test_make_client_has_no_retries():
    config = SimpleNamespace(binance_api_key=SimpleNamespace(get_secret_value=lambda: "k"), binance_testnet=False)
    assert bf.make_client(config)._max_retries == 0


# ── C-R05: arguments, dates, repair planning, networks ────────────────────


def _args(**kw):
    base = {"start": None, "end": None, "days_back": 365, "requests_per_5min": 300, "max_requests": None,
            "pause": 0.5, "repair": False, "dry_run": False}
    base.update(kw)
    return SimpleNamespace(**base)


def test_parse_utc_converts_aware_values_and_treats_naive_as_utc():
    assert bf.parse_utc("2026-01-01") == int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    assert bf.parse_utc("2026-01-01T05:00:00+05:00") == bf.parse_utc("2026-01-01T00:00:00")
    assert bf.parse_utc("2026-01-01T00:00:00Z") == bf.parse_utc("2026-01-01")
    with pytest.raises(ValueError):
        bf.parse_utc("yesterday")


@pytest.mark.parametrize(
    "kw",
    [
        {"start": "2026-02-01", "end": "2026-01-01"},
        {"start": "2026-01-01", "end": "2026-01-01"},
        {"end": "2099-01-01"},
        {"start": "2001-01-01"},
        {"days_back": 0}, {"days_back": 99999},
        {"requests_per_5min": 0}, {"requests_per_5min": 501},
        {"max_requests": 0}, {"pause": -1.0},
        {"repair": True}, {"repair": True, "start": "2026-01-01"},
        {"repair": True, "dry_run": True, "start": "2026-01-01", "end": "2026-02-01"},
    ],
)
def test_resolve_window_rejects_invalid_arguments(kw):
    with pytest.raises(ValueError):
        bf.resolve_window(_args(**kw), NOW)


def test_resolve_window_accepts_a_valid_repair_window():
    start, end = bf.resolve_window(_args(repair=True, start="2026-01-01", end="2026-02-01"), NOW)
    assert start is not None and start < end


def test_parse_symbols():
    assert bf.parse_symbols("btcusdt, ethusdt,BTCUSDT") == ["BTCUSDT", "ETHUSDT"]
    assert bf.parse_symbols("ALL") is None
    for bad in ("", "btc/usdt", "BTC USDT;DROP"):
        with pytest.raises(ValueError):
            bf.parse_symbols(bad)


def test_plan_repair_ranges_covers_leading_internal_and_trailing_gaps_within_the_window():
    stored = [8 * H * i for i in (3, 4, 5, 7, 8, 9)]                 # hole at 6
    ranges = bf.plan_repair_ranges(stored, 0, 100 * H)
    assert any(a == 0 and b < 24 * H for a, b in ranges)             # leading
    assert any(a <= 48 * H <= b for a, b in ranges)                  # internal hole
    assert any(b == 100 * H and a > 72 * H for a, b in ranges)       # trailing
    assert all(0 <= a <= b <= 100 * H for a, b in ranges)
    assert bf.plan_repair_ranges([], 5, 50) == [(5, 50)]
    assert bf.plan_repair_ranges([8 * H], 0, 50 * H) == [(0, 50 * H)]
    full = [8 * H * i for i in range(1, 13)]
    assert bf.plan_repair_ranges(full, 8 * H, 96 * H) == []


@pytest.mark.asyncio
async def test_testnet_requires_explicit_permission(monkeypatch):
    monkeypatch.setattr(bf, "get_config", lambda: SimpleNamespace(binance_testnet=True))
    monkeypatch.setattr(bf, "configure_logging", lambda c: None)
    args = bf.build_parser().parse_args(["--symbols", "BTCUSDT", "--days-back", "2"])
    assert await bf.run(args) == 2


def test_estimate_is_bounded_by_interval():
    low, high = bf.estimate_requests(10, 365)
    assert 10 <= low < high


# ── C-R07: edge and interval evidence ──────────────────────────────────────


def test_invalid_first_interval_does_not_certify_the_leading_edge():
    # exact settlements at 16h, 32h, 40h, 48h; exposure 1h..15h must NOT be supported
    s = FundingSchedule(0.0, 8 * H, _exact([16 * H, 32 * H, 40 * H, 48 * H]), strict=True)
    rep = s.coverage("AAAUSDT", 1 * H, 15 * H)
    assert rep.unknown_leading is not None and not rep.supported


def test_invalid_last_interval_does_not_certify_the_trailing_edge():
    s = FundingSchedule(0.0, 8 * H, _exact([8 * H, 16 * H, 24 * H, 40 * H]), strict=True)
    rep = s.coverage("AAAUSDT", 9 * H, 44 * H)
    assert rep.unknown_trailing is not None and not rep.supported


def test_uncorroborated_edge_interval_is_unknown_but_corroborated_one_is_supported():
    changed = FundingSchedule(0.0, 8 * H, _exact([8 * H, 12 * H, 20 * H, 28 * H]), strict=True)
    assert changed.coverage("AAAUSDT", 4 * H, 10 * H).unknown_leading is not None     # 4h then 8h: not corroborated
    steady = FundingSchedule(0.0, 8 * H, _exact([8 * H, 16 * H, 24 * H, 32 * H]), strict=True)
    assert steady.coverage("AAAUSDT", 1 * H, 20 * H).unknown_leading is None
    two = FundingSchedule(0.0, 8 * H, _exact([8 * H, 16 * H]), strict=True)           # one valid interval, no contradiction
    assert two.coverage("AAAUSDT", 1 * H, 12 * H).unknown_leading is None


def test_single_neighbour_evidence_makes_a_hole_ambiguous_not_missing():
    missing, ambiguous = analyse_gaps([0, 8 * H, 24 * H, 32 * H])                      # only one interval each side
    assert not missing and ambiguous == [(8 * H, 24 * H)]
    missing, ambiguous = analyse_gaps([0, 8 * H, 16 * H, 32 * H, 40 * H, 48 * H])     # two each side: corroborated
    assert [m[0] for m in missing] == [24 * H] and not ambiguous


def test_isolated_longer_valid_interval_between_shorter_ones_is_ambiguous():
    # 0h, 1h, 3h, 4h: the 2h gap is a missing 2h settlement OR a 1h -> 2h -> 1h interval change
    missing, ambiguous = analyse_gaps([0, 1 * H, 3 * H, 4 * H])
    assert not missing and ambiguous == [(1 * H, 3 * H)]
    sched = FundingSchedule(0.0, 8 * H, _exact([0, 1 * H, 3 * H, 4 * H]), strict=True)
    rep = sched.coverage("AAAUSDT", 0, 4 * H)
    assert rep.ambiguous == ((1 * H, 3 * H),) and not rep.known_missing and not rep.supported
    # two corroborating intervals per side keep the established "known missing" classification
    missing, ambiguous = analyse_gaps([0, 1 * H, 2 * H, 4 * H, 5 * H, 6 * H])
    assert [m[0] for m in missing] == [3 * H] and not ambiguous


def test_interval_change_with_valid_gap_is_neither_missing_nor_ambiguous():
    assert analyse_gaps([0, 8 * H, 16 * H, 20 * H, 24 * H, 28 * H]) == ([], [])


# ── C-R08: one consistent universe ─────────────────────────────────────────


def test_engine_rejects_a_schedule_that_disagrees_with_the_config_mode():
    with pytest.raises(ValueError):
        Backtester(cfg(), Scripted({}), FundingSchedule(0.0001, 8 * H, strict=True))
    with pytest.raises(ValueError):
        Backtester(cfg(funding_mode="strict"), Scripted({}), FundingSchedule(0.0001, 8 * H, strict=False))
    Backtester(cfg(funding_mode="strict"), Scripted({}))          # default schedule follows the config
    assert Backtester(cfg(funding_mode="strict"), Scripted({})).funding.strict is True


def test_strict_run_reports_only_replayed_symbols_and_all_excluded_is_insufficient_data():
    from backtest.metrics import compute_metrics

    stored = {"AAAUSDT": _exact([8 * H * i for i in range(40)])["AAAUSDT"]}
    bars = {"AAAUSDT": _bars(20), "BBBUSDT": _bars(20)}               # BBB has no settlement evidence at all
    result = Backtester(cfg(funding_mode="strict"), Scripted({}), FundingSchedule(0.0, 8 * H, stored, strict=True)).run(bars)
    assert result.replayed_symbols == ["AAAUSDT"] and set(result.funding_excluded) == {"BBBUSDT"}
    assert result.symbols == 1 and not result.insufficient_data
    assert compute_metrics(result)["replayed_symbols"] == ["AAAUSDT"]

    none = Backtester(cfg(funding_mode="strict"), Scripted({}), FundingSchedule(0.0, 8 * H, {}, strict=True)).run(bars)
    assert none.insufficient_data and none.replayed_symbols == [] and none.symbols == 0 and not none.trades
    assert compute_metrics(none)["insufficient_data"]
    assert Backtester(cfg(), Scripted({})).run({}).insufficient_data                    # nothing supplied


def _cli_setup(monkeypatch, tmp_path, settlements, *, mode="strict", issues=None):
    from backtest.data import FundingHistory, ResearchBars
    from backtest.universe import UniverseSelection
    from strategy.base import Bar
    from tools import run_backtest as rb

    start = rb._parse_day("2026-01-01")
    n = 60

    def series(slope):
        return [Bar(start + i * H, 100 + slope * i, 100 + slope * i, 100 + slope * i, 100 + slope * (i + 1), 1.0)
                for i in range(n)]

    bars = {"AAAUSDT": series(1.0), "BTCUSDT": series(-0.5)}

    class FakeDb:
        def __init__(self, *_a, **_k): ...
        async def start(self): ...
        async def stop(self): ...

    async def available(*_a, **_k):
        return list(bars)

    async def select(db, candidates, name):
        return UniverseSelection(name, list(candidates))

    async def research(*_a, symbols, **_k):
        return ResearchBars(bars={symbol: bars[symbol] for symbol in symbols}, coverage={}, excluded={})

    async def funding(db, symbols, s, e, *, allow_snapshot_fallback=False):
        return FundingHistory({k: list(v) for k, v in settlements.items()}, issues=issues or {})

    async def schema(db):
        return ["d7e2b4f9a601"]

    monkeypatch.setattr(rb, "Database", FakeDb)
    monkeypatch.setattr(rb, "get_config", lambda: SimpleNamespace(resolved_database_url="x"))
    monkeypatch.setattr(rb, "available_symbols", available)
    monkeypatch.setattr(rb, "select_universe", select)
    monkeypatch.setattr(rb, "load_research_bars", research)
    monkeypatch.setattr(rb, "load_funding_history", funding)
    monkeypatch.setattr(rb, "read_schema_revisions", schema)
    out = tmp_path / "out"
    args = rb.build_parser().parse_args(
        ["--start", "2026-01-01", "--end", "2026-01-04", "--no-warmup", "--funding-mode", mode,
         "--liquidation-source", "trade", "--out", str(out)])
    return rb, args, out, bars


def test_cli_strict_reports_the_replayed_universe_and_benchmark_consistently(monkeypatch, tmp_path):
    import hashlib
    import json
    from dataclasses import asdict

    from backtest.metrics import buy_and_hold
    from backtest.models import BacktestConfig
    from storage.run_log import CodeProvenance
    from tools import backtest_report

    start_ms = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    good = [Settlement(start_ms + 8 * H * i, 0.0001, EX, 100.0) for i in range(-2, 12)]
    rb, args, out, bars = _cli_setup(monkeypatch, tmp_path, {"AAAUSDT": good})
    monkeypatch.setattr(backtest_report, "detect_code_provenance", lambda *, full: CodeProvenance("git", "a" * 40, False))
    args.symbols = "AAAUSDT,BTCUSDT"
    args.allow_snapshot_funding = True  # explicit flag is overridden by strict mode
    assert asyncio.run(rb.run(args)) == 0
    m = json.loads((out / "metrics.json").read_text())
    assert m["universe"]["traded"] == 1 and m["universe"]["coverage_qualified"] == 2
    assert set(m["universe"]["funding_excluded"]) == {"BTCUSDT"} and m["replayed_symbols"] == ["AAAUSDT"]
    assert m["coverage_summary"]["qualified_symbols"] == 1 and m["coverage_summary"]["funding_excluded_symbols"] == 1
    assert m["buy_and_hold"] == buy_and_hold({"AAAUSDT": bars["AAAUSDT"]}, start_ms)
    assert m["buy_and_hold"]["btc_pct"] is None                       # the excluded BTC series is not benchmarked
    assert m["symbols"] == 1
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["schema_version"] == 3
    assert manifest["code_version"] == "a" * 40
    assert manifest["code_provenance"] == {"source": "git", "revision": "a" * 40, "dirty": False}
    assert manifest["database_schema_revisions"] == ["d7e2b4f9a601"]
    assert manifest["runtime"]["python"] and manifest["runtime"]["dependencies"]["SQLAlchemy"]
    assert datetime.fromisoformat(manifest["started_at_utc"]).tzinfo == UTC
    assert manifest["configuration"]["backtest"] == asdict(BacktestConfig(funding_mode="strict"))
    assert manifest["configuration"]["strategy"] == {"identifier": "ema_cross", "parameters": {
        "fast": 12, "slow": 26, "atr_period": 14, "stop_atr": 2.0, "target_atr": 3.0, "max_bars": 48,
    }}
    assert manifest["configuration"]["funding_policy"] == {
        "mode": "strict", "allow_snapshot_fallback": False, "interval_ms": 8 * H, "assumed_rate_8h": None,
    }
    scope = manifest["research_scope"]
    assert scope["requested_start_ms"] == scope["load_start_ms"] == start_ms
    assert scope["requested_end_ms_exclusive"] == rb._parse_day("2026-01-04")
    assert scope["requested_symbols"] == scope["selected_symbols"] == scope["candle_qualified_symbols"] == [
        "AAAUSDT", "BTCUSDT",
    ]
    assert scope["replayed_symbols"] == ["AAAUSDT"]
    assert scope["funding_exclusions"] == m["universe"]["funding_excluded"]
    assert scope["funding_source"] == MAIN
    assert manifest["outcome"] == {"status": "completed", "reason": None, "exit_code": 0}
    assert manifest["row_counts"] == {
        "coverage_qualified_candles": 120, "replayed_candles": 60,
        "funding_observations": len(good), "funding_issue_times": 0,
        "mark_rows_read": 0, "mark_matched_rows": 0, "mark_qualified_rows": 0, "mark_replayed_rows": 0,
    }
    assert set(manifest["artifacts"]) == {"metrics.json", "coverage.json", "trades.csv", "equity.csv"}
    for name, integrity in manifest["artifacts"].items():
        artifact = (out / name).read_bytes()
        assert integrity == {"sha256": hashlib.sha256(artifact).hexdigest(), "size_bytes": len(artifact)}
    rerun = tmp_path / "reordered"
    args.out = str(rerun)
    args.symbols = "BTCUSDT,AAAUSDT"
    assert asyncio.run(rb.run(args)) == 0
    equivalent = json.loads((rerun / "manifest.json").read_text())
    assert equivalent["run_id"] != manifest["run_id"]
    for key in ("inputs_sha256", "configuration_sha256", "research_scope_sha256", "universe_symbols_sha256"):
        assert equivalent[key] == manifest[key]
    assert equivalent["artifacts"] == manifest["artifacts"]


def test_cli_returns_explicit_insufficient_data_when_every_symbol_is_excluded(monkeypatch, tmp_path, capsys):
    import json as _json

    rb, args, out, _ = _cli_setup(monkeypatch, tmp_path, {})
    assert asyncio.run(rb.run(args)) == 2
    assert "INSUFFICIENT DATA" in capsys.readouterr().err
    m = _json.loads((out / "metrics.json").read_text())
    assert m["insufficient_data"] and m["replayed_symbols"] == []
    manifest = _json.loads((out / "manifest.json").read_text())
    assert manifest["research_scope"]["replayed_symbols"] == [] and manifest["row_counts"]["replayed_candles"] == 0
    assert manifest["outcome"] == {"status": "insufficient_data", "reason": "strict_funding_coverage", "exit_code": 2}
    assert len(manifest["artifacts"]) == 4


def test_cli_compat_keeps_every_symbol(monkeypatch, tmp_path):
    import json as _json

    rb, args, out, _ = _cli_setup(monkeypatch, tmp_path, {}, mode="compat")
    assert asyncio.run(rb.run(args)) == 0
    m = _json.loads((out / "metrics.json").read_text())
    assert m["universe"]["traded"] == 2 and not m["universe"]["funding_excluded"]


@pytest.mark.parametrize("mutation", ["candle", "funding_rate", "settlement_mark", "funding_issue", "configuration"])
def test_manifest_fingerprints_track_distinct_changes(monkeypatch, tmp_path, mutation):
    import json
    from dataclasses import replace

    start_ms = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    settlements = {"AAAUSDT": [Settlement(start_ms + 8 * H, 0.001, EX, 100.0)]}
    issues = {"AAAUSDT": []}
    rb, args, out, bars = _cli_setup(monkeypatch, tmp_path, settlements, mode="compat", issues=issues)
    assert asyncio.run(rb.run(args)) == 0
    original = json.loads((out / "manifest.json").read_text())

    if mutation == "candle":
        bars["AAAUSDT"][0] = replace(bars["AAAUSDT"][0], volume=2.0)
    elif mutation == "funding_rate":
        settlements["AAAUSDT"][0] = settlements["AAAUSDT"][0]._replace(rate=0.002)
    elif mutation == "settlement_mark":
        settlements["AAAUSDT"][0] = settlements["AAAUSDT"][0]._replace(mark_price=101.0)
    elif mutation == "funding_issue":
        issues["AAAUSDT"].append(start_ms + 16 * H)
    else:
        args.leverage = 4.0

    revised_out = tmp_path / "revised"
    args.out = str(revised_out)
    assert asyncio.run(rb.run(args)) == 0
    revised = json.loads((revised_out / "manifest.json").read_text())
    assert (revised["inputs_sha256"] != original["inputs_sha256"]) == (mutation != "configuration")
    assert (revised["configuration_sha256"] != original["configuration_sha256"]) == (mutation == "configuration")
    assert (revised["research_scope_sha256"] != original["research_scope_sha256"]) == (mutation == "funding_issue")
    assert revised["universe_symbols_sha256"] == original["universe_symbols_sha256"]
    if mutation == "funding_issue":
        assert revised["research_scope"]["unresolved_funding_issue_times_ms"] == {"AAAUSDT": [start_ms + 16 * H]}


def test_research_scope_fingerprint_tracks_coverage_metadata(monkeypatch, tmp_path):
    import json
    from dataclasses import replace

    from backtest.data import ResearchBars, assess_symbol_coverage

    rb, args, out, bars = _cli_setup(monkeypatch, tmp_path, {}, mode="compat")
    del bars["BTCUSDT"]
    series = bars["AAAUSDT"]
    series.extend(replace(series[-1], open_time_ms=series[0].open_time_ms + i * H) for i in range(60, 72))
    start_ms = series[0].open_time_ms
    report = assess_symbol_coverage("AAAUSDT", series, requested_start_ms=start_ms,
                                    requested_end_ms=start_ms + 72 * H, data_start_ms=start_ms, bar_ms=H)
    assert report.sufficient
    coverage = {"AAAUSDT": report}

    async def research(*args, **kwargs):
        return ResearchBars(bars, coverage, {})

    monkeypatch.setattr(rb, "load_research_bars", research)
    assert asyncio.run(rb.run(args)) == 0
    original = json.loads((out / "manifest.json").read_text())
    coverage["AAAUSDT"] = replace(report, onboard_date_ms=start_ms - H)
    revised_out = tmp_path / "revised"
    args.out = str(revised_out)
    assert asyncio.run(rb.run(args)) == 0
    revised = json.loads((revised_out / "manifest.json").read_text())
    assert revised["inputs_sha256"] == original["inputs_sha256"]
    assert revised["configuration_sha256"] == original["configuration_sha256"]
    assert revised["research_scope_sha256"] != original["research_scope_sha256"]


@pytest.mark.parametrize(("reason", "exit_code"), [
    ("no_symbols_in_universe", 1), ("insufficient_candle_coverage", 2), ("funding_history_unavailable", 2),
])
def test_early_return_publishes_only_the_attempt_manifest(monkeypatch, tmp_path, reason, exit_code):
    import json

    from backtest.data import ResearchBars
    from backtest.universe import UniverseSelection

    rb, args, out, _ = _cli_setup(monkeypatch, tmp_path, {})

    async def no_eligible_symbols(db, candidates, universe):
        return UniverseSelection(universe, [], excluded=candidates)

    async def absent_candles(*args, **kwargs):
        return ResearchBars({}, {}, {"AAAUSDT": "missing_complete_bars"})

    async def funding_unavailable(*args, **kwargs):
        raise FundingDataError("Settlement table is missing")

    if exit_code == 1:
        monkeypatch.setattr(rb, "select_universe", no_eligible_symbols)
    elif reason == "insufficient_candle_coverage":
        monkeypatch.setattr(rb, "load_research_bars", absent_candles)
    else:
        monkeypatch.setattr(rb, "load_funding_history", funding_unavailable)
    assert asyncio.run(rb.run(args)) == exit_code
    assert {f.name for f in out.iterdir()} == {"manifest.json"}
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["outcome"] == {"status": "insufficient_data", "reason": reason, "exit_code": exit_code}
    assert manifest["artifacts"] == {} and manifest["research_scope"]["replayed_symbols"] == []
    if reason == "insufficient_candle_coverage":
        assert manifest["research_scope"]["candle_exclusions"] == {"AAAUSDT": "missing_complete_bars"}


def test_cli_rejects_reusing_a_report_directory_before_starting_a_run(monkeypatch, tmp_path, capsys):
    rb, args, out, _ = _cli_setup(monkeypatch, tmp_path, {}, mode="compat")
    assert asyncio.run(rb.run(args)) == 0
    original = {file.name: file.read_bytes() for file in out.iterdir()}

    def unexpected_access():
        pytest.fail("An existing output directory should be rejected before database access")

    monkeypatch.setattr(rb, "get_config", unexpected_access)
    assert asyncio.run(rb.run(args)) == 1
    assert "No run started" in capsys.readouterr().err
    assert {file.name: file.read_bytes() for file in out.iterdir()} == original


@pytest.mark.parametrize("phase", ["staged_write", "publish"])
def test_report_interruption_cannot_leave_a_completed_manifest(monkeypatch, tmp_path, phase):
    rb, args, out, _ = _cli_setup(monkeypatch, tmp_path, {}, mode="compat")
    original_open, original_rename = Path.open, Path.rename

    def interrupted_write(path, *args, **kwargs):
        if path.name == "equity.csv":
            raise OSError("interrupted stage write")
        return original_open(path, *args, **kwargs)

    def interrupted_publish(path, target):
        if path.name == "equity.csv":
            raise OSError("interrupted publication")
        return original_rename(path, target)

    if phase == "staged_write":
        monkeypatch.setattr(Path, "open", interrupted_write)
    else:
        monkeypatch.setattr(Path, "rename", interrupted_publish)
    with pytest.raises(OSError, match="interrupted"):
        asyncio.run(rb.run(args))
    assert out.is_dir() and not (out / "manifest.json").exists()
    assert (out / "metrics.json").exists() == (phase == "publish")
    assert asyncio.run(rb.run(args)) == 1  # the interrupted path stays reserved


def test_cli_manifest_excludes_credentials_and_does_not_change_financial_results(monkeypatch, tmp_path):
    import csv
    import json

    from backtest.metrics import compute_metrics
    from backtest.models import BacktestConfig
    from strategy.base import Bar
    from strategy.ema_cross import EmaCrossStrategy

    start_ms = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    exact = [Settlement(start_ms + 8 * H * i, 0.001, EX, 105.0) for i in range(1, 9)]
    settlements = {"AAAUSDT": exact}
    rb, args, out, bars = _cli_setup(monkeypatch, tmp_path, settlements, mode="compat")
    del bars["BTCUSDT"]
    prices = [100.0 + (i % 24 if i % 24 < 12 else 24 - i % 24) for i in range(72)]
    bars["AAAUSDT"] = [Bar(start_ms + i * H, p, p + 1, p - 1, p, 1.0) for i, p in enumerate(prices)]
    args.fast, args.slow, args.stop_atr, args.target_atr, args.max_bars = 2, 4, 5.0, 300.0, 10
    options = {k: getattr(args, k) for k in ("fast", "slow", "stop_atr", "target_atr", "max_bars")}
    config = BacktestConfig()
    expected = Backtester(config, EmaCrossStrategy(**options), FundingSchedule(
        config.assumed_funding_8h, config.funding_interval_ms, settlements,
    )).run(bars)
    assert expected.trades and expected.funding_actual

    database_url = "postgresql+asyncpg://private-user:private-password@private-host/private-db"
    monkeypatch.setattr(rb, "get_config", lambda: SimpleNamespace(resolved_database_url=database_url))
    monkeypatch.setenv("BINANCE_API_SECRET", "test-secret-outside-manifest")
    args.database_url = database_url
    args.credentials = "test-secret-not-a-backtest-option"
    assert asyncio.run(rb.run(args)) == 0
    raw_manifest = (out / "manifest.json").read_text()
    for secret in (database_url, "private-password", "test-secret-outside-manifest", args.credentials):
        assert secret not in raw_manifest
        assert all(secret not in file.read_text() for file in out.iterdir())
    metrics = json.loads((out / "metrics.json").read_text())
    expected_metrics = compute_metrics(expected)
    for field in ("final_equity", "total_return_pct", "funding_paid_stored", "funding_paid_assumed"):
        assert metrics[field] == expected_metrics[field]
    assert json.loads(raw_manifest)["funding_applied"] == {
        "rate_source_counts": expected.funding_counts, "price_source_counts": expected.funding_price_counts,
    }
    with (out / "equity.csv").open(newline="") as fh:
        assert [(int(row["time_ms"]), float(row["equity"])) for row in csv.DictReader(fh)] == expected.equity_curve
    with (out / "trades.csv").open(newline="") as fh:
        assert [float(row["net_pnl"]) for row in csv.DictReader(fh)] == [t.net_pnl for t in expected.trades]


# ── C-R09: conflicts and unsupported evidence ──────────────────────────────


def test_recorded_conflict_or_special_evidence_makes_strict_coverage_unsupported():
    times = [8 * H * i for i in range(20)]
    clean = FundingSchedule(0.0, 8 * H, _exact(times), strict=True)
    assert clean.coverage("AAAUSDT", 16 * H, 100 * H).supported
    flagged = FundingSchedule(0.0, 8 * H, _exact(times), strict=True, issues={"AAAUSDT": [40 * H]})
    rep = flagged.coverage("AAAUSDT", 16 * H, 100 * H)
    assert rep.unsupported_evidence == (40 * H,) and not rep.supported
    assert "conflicting/Special" in "; ".join(rep.reasons())
    assert flagged.coverage("AAAUSDT", 60 * H, 100 * H).supported        # outside the window: not affected
    strict = Backtester(
        cfg(funding_mode="strict"), Scripted({}), FundingSchedule(0.0, 8 * H, _exact(times), strict=True, issues={"AAAUSDT": [40 * H]}),
    ).run({"AAAUSDT": [flat(i) for i in range(5, 60)]})
    assert "AAAUSDT" in strict.funding_excluded and strict.insufficient_data


def test_in_page_conflicting_duplicate_is_recorded_withdrawn_and_stops_the_page():
    t = [START + i * 8 * H for i in range(4)]
    page = [item("AAAUSDT", t[0]), item("AAAUSDT", t[1], "0.0001"), item("AAAUSDT", t[1], "0.0009"), item("AAAUSDT", t[2])]
    c = _check(page, request_start_ms=t[0], request_end_ms=t[3])
    assert [r["settlement_ms"] for r in c.rows] == [t[0]]                 # neither observation of t[1] is trusted
    assert c.verified_through_ms == t[0] and [x for x, _ in c.conflict_times] == [t[1]] and c.rejected
    same = _check([item("AAAUSDT", t[1]), item("AAAUSDT", t[1])], request_start_ms=t[0], request_end_ms=t[3])
    assert same.rejected and not same.conflict_times                       # an identical repeat is rejected, not evidence
    mixed = _check([item("AAAUSDT", t[1]), item("AAAUSDT", t[1], rateType="Special")], request_start_ms=t[0], request_end_ms=t[3])
    assert [x for x, _ in mixed.conflict_times] == [t[1]] and not mixed.rows and mixed.special == 0


@pytest.mark.asyncio
async def test_backfill_persists_in_page_conflicts_through_the_note_hook_and_cursor_stays_verified():
    t = [START + i * 8 * H for i in range(4)]

    async def get(path, params):
        return [item("AAAUSDT", t[0]), item("AAAUSDT", t[1]), item("AAAUSDT", t[1], "0.0009")]

    noted: list[Any] = []
    stored: list[int] = []

    async def note(kind, items):
        noted.append((kind, [x for x, _ in items]))

    async def write(rows):
        stored.extend(r["settlement_ms"] for r in rows)
        return bf.repository.FundingStoreResult(len(rows), 0, ())

    rep = await _range(get, t[0], t[3], write=write, note=note)
    assert noted == [("CONFLICT", [t[1]])] and stored == [t[0]]
    assert not rep.complete and rep.needs_review and rep.last_ms == t[0]


def test_in_page_conflict_evidence_excludes_the_interval_in_strict_research():
    times = [8 * H * i for i in range(30)]
    flagged = FundingSchedule(0.0, 8 * H, _exact([x for x in times if x != 80 * H]), strict=True, issues={"AAAUSDT": [80 * H]})
    rep = flagged.coverage("AAAUSDT", 72 * H, 100 * H)
    assert rep.unsupported_evidence == (80 * H,) and not rep.supported
    result = Backtester(cfg(funding_mode="strict"), Scripted({}), flagged).run({"AAAUSDT": [flat(i) for i in range(73, 100)]})
    assert "AAAUSDT" in result.funding_excluded and result.insufficient_data


def test_backfill_records_special_rates_as_issues():
    times = [START + i * 8 * H for i in range(4)]
    get, _ = server("AAAUSDT", times, specials={times[1]})
    noted: list[Any] = []

    async def note(kind, items):
        noted.append((kind, items))

    asyncio.run(_range(get, times[0], times[-1], note=note))
    assert noted and noted[0][0] == "SPECIAL" and [t for t, _ in noted[0][1]] == [times[1]]


# ── storage (PostgreSQL) ───────────────────────────────────────────────────

_DB = os.getenv("DAEVAI_RUN_DB_TESTS") == "1"
_pg = pytest.mark.skipif(not _DB, reason="opt-in PostgreSQL integration (DAEVAI_RUN_DB_TESTS=1 at head d7e2b4f9a601)")


@_pg
@pytest.mark.asyncio
async def test_postgres_store_conflicts_sources_resume_loader_and_schema():
    from sqlalchemy import delete, text

    from core.config import get_config
    from core.database import Database
    from storage import repository
    from storage.models import (
        FUNDING_SETTLEMENT_SOURCE_TESTNET,
        FundingRateRecord,
        FundingSettlementIssueRecord,
        FundingSettlementRecord,
    )
    from tools.backtest_report import read_schema_revisions

    sym = "FUNDT" + uuid4().hex[:8].upper()
    db = Database(get_config().resolved_database_url)
    await db.start()
    t0 = START
    try:
        assert await read_schema_revisions(db) == ["d7e2b4f9a601"]
        async with db.session() as session:
            version = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            cols = (await session.execute(text(
                "SELECT column_name, numeric_precision, numeric_scale FROM information_schema.columns "
                "WHERE table_name='funding_settlements' ORDER BY ordinal_position"))).all()
            pk = (await session.execute(text(
                "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum = ANY(i.indkey) "
                "WHERE i.indrelid='funding_settlements'::regclass AND i.indisprimary ORDER BY a.attname"))).scalars().all()
        assert version == "d7e2b4f9a601"
        assert sorted(pk) == ["settlement_ms", "source", "symbol"]
        assert [c[0] for c in cols] == [c.name for c in FundingSettlementRecord.__table__.columns]
        async with db.session() as session:
            icols = (await session.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name='funding_settlement_issues' "
                "ORDER BY ordinal_position"))).scalars().all()
        assert icols == [c.name for c in FundingSettlementIssueRecord.__table__.columns]
        mark = next(c for c in cols if c[0] == "mark_price")
        assert (mark[1], mark[2]) == (38, 10)

        times = [t0 + i * 8 * H for i in range(6)]
        get, _ = server(sym, times)

        async def write(rows):
            async with db.session() as session:
                return await repository.store_funding_settlements(session, rows)

        first = await _range(get, times[0], times[2], write=write, symbol=sym)
        async with db.session() as session:
            latest = await repository.latest_funding_settlement_ms(session, sym, MAIN)
            wrong = await repository.latest_funding_settlement_ms(session, sym, FUNDING_SETTLEMENT_SOURCE_TESTNET)
        assert first.stored == 3 and latest == times[2] and wrong is None
        second = await _range(get, latest + 1, times[-1], write=write, symbol=sym)
        again = await _range(get, times[0], times[-1], write=write, symbol=sym)
        assert second.stored == 3 and again.stored == 0 and again.identical == 6 and not again.conflicts

        async with db.session() as session:
            res = await repository.store_funding_settlements(session, [{
                "symbol": sym, "settlement_ms": times[0], "source": MAIN, "rate": Decimal("0.0777"),
                "mark_price": None, "observed_ms": 1}])
        assert res.inserted == 0 and len(res.conflicting) == 1
        async with db.session() as session:
            kept = (await session.execute(text(
                "SELECT rate FROM funding_settlements WHERE symbol=:s AND settlement_ms=:t"),
                {"s": sym, "t": times[0]})).scalar_one()
            stored_times = await repository.funding_settlement_times(session, sym, MAIN, times[0], times[-1])
        assert kept == Decimal("0.0001000000") and stored_times == times

        # same rate, different mark price is ALSO a conflict (stored mark was 100.5): kept, reported, recorded
        async with db.session() as session:
            same_rate_other_mark = await repository.store_funding_settlements(session, [{
                "symbol": sym, "settlement_ms": times[2], "source": MAIN, "rate": Decimal("0.0001"),
                "mark_price": Decimal(999), "observed_ms": 1}])
            same_all = await repository.store_funding_settlements(session, [{
                "symbol": sym, "settlement_ms": times[3], "source": MAIN, "rate": Decimal("0.0001"),
                "mark_price": Decimal("100.5"), "observed_ms": 1}])
        assert len(same_rate_other_mark.conflicting) == 1 and same_all.identical == 1 and not same_all.conflicting
        async with db.session() as session:
            mark = (await session.execute(text(
                "SELECT mark_price FROM funding_settlements WHERE symbol=:s AND settlement_ms=:t"),
                {"s": sym, "t": times[2]})).scalar_one()
            issues = await repository.funding_issue_times(session, [sym], MAIN, times[0], times[-1])
        assert mark == Decimal("100.5000000000")
        assert issues == {sym: sorted({times[0], times[2]})}                     # both conflicts recorded, once each
        async with db.session() as session:                                      # repeating is idempotent
            await repository.store_funding_settlements(session, [{
                "symbol": sym, "settlement_ms": times[2], "source": MAIN, "rate": Decimal("0.0001"),
                "mark_price": Decimal(999), "observed_ms": 2}])
            await repository.record_funding_issues(session, sym, MAIN, "SPECIAL", [(times[4], "special")], 3)
        history0 = await load_funding_history(db, [sym], times[0], times[5])
        assert history0.issues == {sym: sorted({times[0], times[2], times[4]})}

        async with db.session() as session:
            await repository.store_funding_settlements(session, [{
                "symbol": sym, "settlement_ms": times[1], "source": FUNDING_SETTLEMENT_SOURCE_TESTNET,
                "rate": Decimal("0.05"), "mark_price": None, "observed_ms": 1}])
        async with db.session() as session:
            session.add(FundingRateRecord(symbol=sym, funding_time_ms=times[1], funding_rate=Decimal("0.0009"),
                                          next_funding_time_ms=times[1]))
            session.add(FundingRateRecord(symbol=sym, funding_time_ms=times[5] + 16 * H,
                                          funding_rate=Decimal("0.0007"), next_funding_time_ms=times[5] + 16 * H))
        history = await load_funding_history(db, [sym], times[0], times[5] + 16 * H)
        by_time = {s.time_ms: s for s in history.settlements[sym]}
        assert by_time[times[0]].rate == pytest.approx(0.0001) and by_time[times[0]].source is EX
        assert by_time[times[1]].rate == pytest.approx(0.0001)                 # not the testnet 0.05
        assert by_time[times[5] + 8 * H].source is RateSource.SNAPSHOT_DERIVED
        assert len(history.settlements[sym]) == 7
    finally:
        async with db.session() as session:
            await session.execute(delete(FundingSettlementRecord).where(FundingSettlementRecord.symbol == sym))
            await session.execute(delete(FundingSettlementIssueRecord).where(FundingSettlementIssueRecord.symbol == sym))
            await session.execute(delete(FundingRateRecord).where(FundingRateRecord.symbol == sym))
        await db.stop()


@_pg
@pytest.mark.asyncio
async def test_postgres_in_page_conflict_is_persisted_and_reaches_strict_eligibility():
    from sqlalchemy import delete

    from core.config import get_config
    from core.database import Database
    from storage import repository
    from storage.models import FundingSettlementIssueRecord, FundingSettlementRecord

    sym = "CONFL" + uuid4().hex[:8].upper()
    t = [START + i * 8 * H for i in range(30)]
    db = Database(get_config().resolved_database_url)
    await db.start()

    async def get(path, params):
        rows = [item(sym, x) for x in t[:12]]
        rows.insert(6, item(sym, t[5], "0.0009"))          # t[5] appears twice with different rates
        return rows

    async def write(rows):
        async with db.session() as session:
            return await repository.store_funding_settlements(session, rows)

    async def note(kind, items):
        async with db.session() as session:
            await repository.record_funding_issues(session, sym, MAIN, kind, items, 1)

    try:
        rep = await _range(get, t[0], t[11], write=write, note=note, symbol=sym)
        assert not rep.complete and rep.stored == 5                          # t[0..4]; t[5] withdrawn
        history = await load_funding_history(db, [sym], t[0], t[11])
        assert history.issues == {sym: [t[5]]}
        assert t[5] not in {s.time_ms for s in history.settlements[sym]}
        schedule = FundingSchedule(0.0, 8 * H, history.settlements, strict=True, issues=history.issues)
        assert not schedule.coverage(sym, t[3], t[8]).supported
        assert schedule.coverage(sym, t[3], t[8]).unsupported_evidence == (t[5],)
    finally:
        async with db.session() as session:
            await session.execute(delete(FundingSettlementRecord).where(FundingSettlementRecord.symbol == sym))
            await session.execute(delete(FundingSettlementIssueRecord).where(FundingSettlementIssueRecord.symbol == sym))
        await db.stop()


def test_migration_chain_keeps_the_merged_revision_and_adds_issues_separately():
    root = Path(__file__).resolve().parents[1] / "storage/migrations/versions"
    merged = (root / "c5d9a3e7f128_add_funding_settlements.py").read_text(encoding="utf-8")
    assert 'down_revision: str | Sequence[str] | None = "f4a1c9d2e730"' in merged
    assert "PRIMARY KEY (symbol, settlement_ms, source)" in merged and "NUMERIC(38,10)" in merged
    assert "funding_settlement_issues" not in merged                      # the merged revision is not edited
    assert "funding_rates" not in merged.split("def upgrade")[1].split("def downgrade")[0]
    assert "cannot downgrade" in merged and "no data is deleted automatically" in merged
    issues = (root / "d7e2b4f9a601_add_funding_settlement_issues.py").read_text(encoding="utf-8")
    assert 'down_revision: str | Sequence[str] | None = "c5d9a3e7f128"' in issues
    assert "PRIMARY KEY (symbol, settlement_ms, source, kind)" in issues and "funding_settlements" not in issues.split("def upgrade")[1]
    assert "cannot downgrade" in issues and "no data is deleted automatically" in issues
    assert asyncio.iscoroutinefunction(bf.run)
