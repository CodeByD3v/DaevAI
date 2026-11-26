import pytest

from backtest.data import (
    _BARS_SQL,
    _SYMBOLS_SQL,
    SymbolAvailability,
    assess_symbol_coverage,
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
