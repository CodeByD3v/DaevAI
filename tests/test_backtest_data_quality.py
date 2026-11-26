from unittest.mock import AsyncMock

import pytest

from backtest.data import (
    _BARS_SQL,
    _SYMBOLS_SQL,
    SymbolAvailability,
    assess_symbol_coverage,
    load_research_bars,
)
from strategy.base import Bar, BarContinuityError, validate_contiguous_bars


def test_backtests_only_load_complete_candles():
    assert "quality = 'COMPLETE'" in str(_BARS_SQL)
    assert "quality = 'COMPLETE'" not in str(_SYMBOLS_SQL)


def test_research_input_must_be_ordered_and_contiguous():
    bars = [Bar(0, 1, 1, 1, 1, 1), Bar(60_000, 1, 1, 1, 1, 1)]
    validate_contiguous_bars(bars, 60_000, symbol="BTCUSDT")
    with pytest.raises(BarContinuityError, match="BTCUSDT"):
        validate_contiguous_bars([bars[0], Bar(180_000, 1, 1, 1, 1, 1)], 60_000, symbol="BTCUSDT")
    with pytest.raises(BarContinuityError, match="observed 0ms"):
        validate_contiguous_bars([bars[0], bars[0]], 60_000, symbol="BTCUSDT")


def _bars(*opens: int) -> list[Bar]:
    return [Bar(open, 1, 1, 1, 1, 1) for open in opens]


def test_coverage_respects_a_known_listing_boundary_without_requiring_older_bars():
    report = assess_symbol_coverage(
        "NEWUSDT", _bars(120_000, 180_000, 240_000, 300_000, 360_000, 420_000, 480_000, 540_000),
        requested_start_ms=240_000, requested_end_ms=600_000, data_start_ms=0, bar_ms=60_000,
        availability=SymbolAvailability(onboard_date_ms=120_000), required_warmup_bars=2,
    )
    assert report.sufficient
    assert report.expected_start_ms == 120_000 and report.actual_start_ms == 120_000
    assert report.requested_expected_bars == report.requested_observed_bars == 6
    assert report.available_warmup_bars == 2


def test_coverage_reports_internal_and_end_boundary_gaps():
    report = assess_symbol_coverage(
        "BTCUSDT", _bars(0, 60_000, 180_000),
        requested_start_ms=0, requested_end_ms=360_000, data_start_ms=0, bar_ms=60_000,
    )
    assert not report.sufficient
    assert report.missing_internal_intervals == ((120_000, 180_000),)
    assert report.missing_intervals == ((120_000, 180_000), (240_000, 360_000))
    assert {"missing_end_boundary", "missing_internal_intervals", "expected_verified_bar_count_not_met"} <= set(report.reasons)


def test_known_delivery_boundary_is_reported_without_demanding_post_delivery_bars():
    report = assess_symbol_coverage(
        "OLDUSDT", _bars(0, 60_000, 120_000, 180_000, 240_000),
        requested_start_ms=0, requested_end_ms=600_000, data_start_ms=0, bar_ms=60_000,
        availability=SymbolAvailability(delivery_date_ms=300_000),
    )
    assert report.expected_end_ms == report.actual_end_ms == 300_000
    assert report.missing_intervals == ()
    assert report.reasons == ("requested_window_crosses_known_delivery",)


def test_coverage_excludes_a_symbol_without_enough_verified_warmup():
    report = assess_symbol_coverage(
        "NEWUSDT", _bars(120_000, 180_000, 240_000, 300_000, 360_000, 420_000),
        requested_start_ms=240_000, requested_end_ms=480_000, data_start_ms=0, bar_ms=60_000,
        availability=SymbolAvailability(onboard_date_ms=120_000), required_warmup_bars=3,
    )
    assert not report.sufficient
    assert report.available_warmup_bars == 2
    assert "insufficient_verified_warmup" in report.reasons


@pytest.mark.parametrize(("start", "end", "data_start", "listing", "warmup", "expected"), [
    (0, 210_000, 0, None, 0, [0, 60_000, 120_000]),
    (30_000, 240_000, 30_000, None, 0, [60_000, 120_000, 180_000]),
    (150_000, 330_000, 30_000, None, 2, [60_000, 120_000, 180_000, 240_000]),
    (180_000, 330_000, 0, 90_000, 1, [120_000, 180_000, 240_000]),
])
async def test_replay_uses_only_validated_full_bars(monkeypatch, start, end, data_start, listing, warmup, expected):
    from backtest import data
    from backtest.engine import Backtester
    from backtest.models import BacktestConfig

    # Include a huge out-of-window price: it must never reach the strategy,
    # benchmark, equity, or end-of-data valuation.
    rows = [Bar(t, 100, 100, 100, 100, 1) for t in range(0, 360_000, 60_000)]
    rows.append(Bar(360_000, 999999, 999999, 999999, 999999, 1))
    monkeypatch.setattr(data, "_load_complete_bars", AsyncMock(return_value={"BTCUSDT": rows}))
    monkeypatch.setattr(data, "_symbol_availability", AsyncMock(return_value={
        "BTCUSDT": SymbolAvailability(onboard_date_ms=listing),
    }))
    research = await load_research_bars(
        None, "1m", requested_start_ms=start, requested_end_ms=end, data_start_ms=data_start,
        symbols=["BTCUSDT"], required_warmup_bars=warmup,
    )
    replay = research.bars["BTCUSDT"]
    report = research.coverage["BTCUSDT"]
    assert [bar.open_time_ms for bar in replay] == expected
    assert len(replay) == report.observed_bars == report.expected_bars
    assert all(bar.open_time_ms >= report.expected_start_ms and bar.open_time_ms + 60_000 <= end for bar in replay)
    assert report.available_warmup_bars >= warmup

    class Recorder:
        name = "record"
        warmup_bars = warmup
        def __init__(self):
            self.seen = []

        def on_bar(self, symbol, bar):
            self.seen.append(bar)

    strategy = Recorder()
    Backtester(BacktestConfig(timeframe="1m"), strategy).run(research.bars, trade_from_ms=start)
    assert strategy.seen == replay
