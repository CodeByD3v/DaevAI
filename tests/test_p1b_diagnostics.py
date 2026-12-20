"""Approved W06 numerical fixtures and optional observer regressions."""

import csv
import json
from dataclasses import replace
from functools import partial
from math import isfinite
from weakref import ref

import pytest

from backtest import engine as engine_module
from backtest.diagnostics import (
    CSV_FIELDS,
    DiagnosticIntegrityError,
    DiagnosticRecorder,
)
from backtest.engine import Backtester
from backtest.funding import FundingSchedule, PriceSource, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory
from backtest.models import BacktestConfig, BacktestResult, TradeRecord
from risk.engine import RiskLimits, size_position
from shared.models import Direction
from strategy.base import TradeIntent
from strategy.validate import validate_entry_prices
from tests.test_backtest_mark_liquidation import H, Scripted, candle
from tools.backtest_report import publish_report
from tools.run_backtest import build_parser, run

CONFIG = BacktestConfig(
    initial_equity=1000, risk_per_trade=.01, leverage=4, taker_fee=0, maker_fee=0, slippage=0,
    maintenance_margin=1 / 30, assumed_funding_8h=0,
)


def _run(bars, orders, *, mode="trade", marks=None, funding=None, start=None, capture=True, **settings):
    config = replace(CONFIG, liquidation_source=mode, **settings)
    history = None
    if mode == "mark":
        history = MarkHistory(
            "1h", start or 0, max(x[-1].open_time_ms for x in bars.values()) + H,
            {s: [MarkBar(b.open_time_ms, b.open, b.high, b.low, b.close) for b in series if b.open_time_ms >= (start or 0)]
             for s, series in (bars if marks is None else marks).items()},
        )
    return Backtester(config, Scripted(orders), funding).run(
        bars, trade_from_ms=start, mark_history=history, capture_diagnostics=capture,
    )


def _rows(result):
    report = result.diagnostics
    assert report is not None
    assert report.rows is not None, (report.status, report.reasons)
    return [dict(zip(CSV_FIELDS, row.cells(i, result.config.timeframe), strict=True))
            for i, row in enumerate(report.rows, 1)]


def _summary(result):
    report = result.diagnostics
    assert report is not None
    assert report.summary is not None, (report.status, report.reasons)
    return report.summary


def _values(row, *keys):
    return tuple(row[key] for key in keys)


def _record(
    recorder, symbol, *, direction=1, start=1, stop=95, target=140, expiry=10,
    entry=100, opening=100, close=110, reference=None, qty=2, margin=50,
    entry_fee=.2, exit_fee=.3, funding=.2, estimated=False, held=2, liquidation=False,
):
    """Feed an already-booked, independently calculated ledger to the observer."""
    recorder.queue(symbol, candle(start - 1))
    recorder.fill(symbol, candle(start, opening, opening, opening, opening), direction,
                  entry, stop, target, expiry, margin, entry_fee, 70)
    if funding:
        recorder.fund(symbol, RateSource.EXACT_SETTLEMENT,
                      PriceSource.ESTIMATED_BAR_CLOSE if estimated else PriceSource.SETTLEMENT_MARK, funding)
    for i in range(start, start + held):
        recorder.hold(symbol, candle(i, entry, max(entry, close), min(entry, close), close))
    risk = qty * abs(entry - stop)
    raw = direction * qty * (close - entry)
    fees = entry_fee + exit_fee
    uncapped = raw - fees - funding
    net = max(uncapped, -margin) if liquidation else uncapped
    end = (start + held) * H
    trade = TradeRecord(
        symbol, "LONG" if direction > 0 else "SHORT", start * H, end, entry, close, qty,
        net + fees + funding, fees, funding, net, risk, net / risk, held, "LIQUIDATED" if liquidation else "END",
        trigger_source="mark" if liquidation else None, trigger_price=69 if liquidation else None,
        exit_boundary_ms=end if liquidation else None,
    )
    recorder.close(trade, close if reference is None else reference, exit_fee, None, liquidation)
    return trade


def _finish(recorder, trades, *, start=0, end=4, max_positions=2, grid=True):
    initial = CONFIG.initial_equity
    result = BacktestResult(
        replace(CONFIG, max_positions=max_positions), "calculator", trades,
        [(start * H, initial), (end * H, initial + sum(t.net_pnl for t in trades))], signals=len(trades),
    )
    result.diagnostics = recorder.finish(result, common_grid=grid)
    return result


@pytest.mark.parametrize(("direction", "stop", "close", "funding", "net"), [
    pytest.param(1, 95, 110, .2, 19.3, id="N01-long"),
    pytest.param(-1, 105, 90, -.2, 19.7, id="N02-short"),
])
def test_accounting_bridge(direction, stop, close, funding, net):
    observer = DiagnosticRecorder(H)
    trade = _record(observer, "A", direction=direction, stop=stop, close=close, funding=funding)
    (row,) = _rows(_finish(observer, [trade], end=3))
    assert _values(row, "initial_risk_usdt", "entry_notional_usdt", "allocated_margin_usdt",
                   "raw_gross_usdt", "booked_gross_usdt", "entry_fee_usdt", "exit_fee_usdt", "signed_funding_usdt",
                   "net_usdt", "booked_gross_r", "net_r") == pytest.approx(
        (10, 200, 50, 20, 20, .2, .3, funding, net, 2, net / 10),
    )
    assert _values(row, "decision_ms", "entry_ms", "decision_to_fill_ms", "signal_to_entry_bar_steps",
                   "held_hours", "reserved_margin_hours", "net_per_reserved_margin_hour") == pytest.approx(
        (H, H, 0, 1, 2, 100, net / 100),
    )


@pytest.mark.parametrize("direction", [Direction.LONG, Direction.SHORT])
def test_n03_exact_extrema_and_first_intervals(direction):
    bars = {"A": [candle(0), candle(1, 100, 110, 94, 100), candle(2, 100, 116, 98, 100)]}
    long = direction is Direction.LONG
    (row,) = _rows(_run(
        bars, {("A", 0): TradeIntent(direction, 80 if long else 120, 150 if long else 50, 3)},
        leverage=3, risk_per_trade=.04,
    ))
    favorable = (16, 32, .8, H, 2 * H) if long else (6, 12, .3, 0, H)
    adverse = (6, 12, .3, 0, H) if long else (16, 32, .8, H, 2 * H)
    for prefix, expected in (("mfe", favorable), ("mae", adverse)):
        assert _values(row, *(prefix + "_" + field for field in (
            "price_lo", "usdt_hi", "r_hi", "first_elapsed_ms_lo", "first_elapsed_ms_hi",
        ))) == pytest.approx(expected)
        assert row[prefix + "_time_support"] == "observed_full_bar"
    assert row["full_bars_observed"] == 2


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("candles", "prices", "hours", "cash", "reserve", "rate"), [
    pytest.param([(100, 108, 97, 104), (104, 130, 88, 101)], (8, 30, 3, 12),
                 (1, 2), -10, 100, (-.2, -.1), id="N04-intrabar"),
    pytest.param([(100, 106, 99, 100), (94, 140, 70, 94)], (6, 6, 1, 1),
                 (1, 1), -12, 100, (-.24, -.24), id="N05-opening"),
    pytest.param([(100, 118, 94, 100)], (0, 18, 0, 6), (0, 1),
                 -10, 50, (None, None), id="N06-entry-bar"),
])
def test_stop_clock_and_excursion_ranges(mode, candles, prices, hours, cash, reserve, rate):
    bars = {"A": [candle(0), *(candle(i, *b) for i, b in enumerate(candles, 1))]}
    (row,) = _rows(_run(bars, {("A", 0): TradeIntent(Direction.LONG, 95, 140, 10)}, mode=mode))
    assert row["exit_reason"] == "STOP"
    assert _values(row, "mfe_price_lo", "mfe_price_hi", "mae_price_lo", "mae_price_hi") == prices
    assert _values(row, "mfe_usdt_lo", "mfe_usdt_hi", "mae_usdt_lo", "mae_usdt_hi") == tuple(x * 2 for x in prices)
    assert _values(row, "mfe_r_lo", "mfe_r_hi", "mae_r_lo", "mae_r_hi") == pytest.approx(tuple(x / 5 for x in prices))
    assert _values(row, "held_hours_lo", "held_hours_hi", "net_usdt", "reserved_margin_hours") == (*hours, cash, reserve)
    assert _values(row, "held_margin_hours_lo", "held_margin_hours_hi") == tuple(x * 50 for x in hours)
    assert _values(row, "net_per_held_margin_hour_lo", "net_per_held_margin_hour_hi") == rate
    if hours[0] != hours[1]:
        assert _values(row, "held_hours", "mfe_first_elapsed_ms_lo", "mae_first_elapsed_ms_hi") == (None, None, None)


def test_n07_immediate_mark_liquidation_uses_one_slot_and_no_holding_time():
    trade = {s: [candle(0), candle(1), candle(2)] for s in ("A", "B")}
    marks = {**trade, "A": [candle(0), candle(1, 69, 100, 69, 100), candle(2)]}
    orders = {(s, 0): TradeIntent(Direction.LONG, 65, 140, 10, confidence=rank)
              for s, rank in (("A", 2), ("B", 1))}
    result = _run(
        trade, orders, mode="mark", marks=marks, leverage=3, max_positions=1, risk_per_trade=.07,
        taker_fee=.001, liquidation_fee=.01, funding=FundingSchedule(0, stored={
            "A": [Settlement(H, .001, RateSource.EXACT_SETTLEMENT, 100)],
        }),
    )
    (row,) = _rows(result)
    assert result.skipped == {"max_positions": 1}
    assert _values(row, "held_hours", "held_margin_hours_lo", "mfe_price_hi", "mae_price_hi",
                   "raw_gross_usdt", "booked_gross_usdt", "entry_fee_usdt", "exit_fee_usdt",
                   "signed_funding_usdt", "net_usdt") == pytest.approx((0, 0, 0, 0, 0, 0, .2, 2, 0, -2.2))
    assert _values(row, "exit_ms_lo", "exit_ms_hi", "allocation_release_ms") == (H, H, 2 * H)
    assert row["reserved_margin_hours"] == pytest.approx(200 / 3)
    assert row["net_per_reserved_margin_hour"] == pytest.approx(-.033)
    assert _values(row, "net_per_held_margin_hour_lo", "mfe_first_elapsed_ms_lo") == (None, None)
    assert result.equity_curve[-1][1] == pytest.approx(997.80)


def test_n08_n19_capped_liquidation_and_reconciliation():
    observer = DiagnosticRecorder(H)
    a = _record(observer, "A")
    b = _record(observer, "B", stop=55, close=60, margin=200 / 3, exit_fee=1.2, liquidation=True)
    result = _finish(observer, [a, b], end=3)
    _, row = _rows(result)
    assert _values(row, "initial_risk_usdt", "raw_gross_usdt", "booked_gross_usdt",
                   "cap_adjustment_usdt", "net_usdt", "raw_gross_r", "net_r") == pytest.approx(
        (90, -80, -65.0666666667, 14.9333333333, -66.6666666667, -80 / 90, -20 / 27),
    )
    summary = _summary(result)
    assert _values(summary["portfolio"], "raw_gross_usdt", "booked_gross_usdt", "entry_fee_usdt", "exit_fee_usdt",
                   "signed_funding_usdt", "net_usdt", "risk_weighted_net_r", "mean_net_r") == pytest.approx(
        (-60, -45.0666666667, .4, 1.5, .4, -47.3666666667, -.473666666667, .59462963),
    )
    assert _values(summary["reconciliation"], "final_equity_usdt", "residual_usdt") == pytest.approx((952.6333333333, 0))
    assert summary["groups"]["exit_reason"]["LIQUIDATED"]["net_usdt"] == pytest.approx(-200 / 3)


@pytest.mark.parametrize("estimated", [False, True])
@pytest.mark.parametrize("direction", [Direction.LONG, Direction.SHORT])
def test_n09_exact_rate_fallback_price_and_cutoff(estimated, direction):
    rate = .001
    data = {"A": [candle(0), candle(1, 100, 110, 100, 110), candle(2)]}
    long = direction is Direction.LONG
    result = _run(
        data, {("A", 0): TradeIntent(direction, 95 if long else 115, 130 if long else 70, 1)},
        mode="mark", marks={"A": [candle(i) for i in range(3)]}, taker_fee=.001, risk_per_trade=.01 if long else .03,
        funding=FundingSchedule(0, stored={"A": [
            Settlement(t, rate, RateSource.EXACT_SETTLEMENT, price)
            for t, price in ((H, 100), (2 * H, None if estimated else 100), (3 * H, 100))
        ]}),
    )
    (row,) = _rows(result)
    amount = (.22 if estimated else .20) * (1 if direction is Direction.LONG else -1)
    assert row["funding_count_exact_settlement"] == 1
    assert _values(row, "signed_funding_usdt", "funding_usdt_exact_settlement") == pytest.approx((amount, amount))
    assert _values(row, "funding_count_settlement_mark", "funding_count_estimated_bar_close") == (
        (0, 1) if estimated else (1, 0)
    )
    observer = DiagnosticRecorder(H)
    sign = 1 if direction is Direction.LONG else -1
    trade = _record(observer, "A", direction=sign, stop=95 if sign > 0 else 105,
                    close=100, funding=amount, estimated=estimated)
    (zero_gross,) = _rows(_finish(observer, [trade], end=3))
    assert zero_gross["net_usdt"] == pytest.approx(-.5 - amount)


def test_n10_n11_slippage_once_and_sizer_output():
    observer = DiagnosticRecorder(H)
    a = _record(observer, "A", entry=101, close=108.90, reference=110)
    sized = size_position(1000, 900, 100, 5, RiskLimits(risk_per_trade=.1, leverage=2))
    assert sized is not None
    assert _values({"q": sized.quantity, "risk": sized.risk_amount, "value": sized.notional},
                   "q", "risk", "value") == pytest.approx((1.98, 9.90, 198))
    b = _record(observer, "B", qty=sized.quantity, margin=sized.notional / 2, funding=0)
    row_a, row_b = _rows(_finish(observer, [a, b], end=3))
    assert _values(row_a, "initial_risk_usdt", "reference_gross_usdt", "entry_slippage_usdt", "exit_slippage_usdt",
                   "raw_gross_usdt", "booked_gross_usdt", "net_usdt", "raw_gross_r", "net_r") == pytest.approx(
        (12, 20, 2, 2.2, 15.8, 15.8, 15.1, 15.8 / 12, 15.1 / 12),
    )
    assert _values(row_b, "initial_risk_usdt", "quantity", "entry_notional_usdt",
                   "allocated_margin_usdt", "raw_gross_usdt", "net_usdt") == pytest.approx(
        (9.90, 1.98, 198, 99, 19.80, 19.30),
    )


def test_n12_overlap_and_n13_unsupported_allocation_grid():
    observer = DiagnosticRecorder(H)
    a = _record(observer, "A", start=0, entry_fee=0, exit_fee=0, funding=0, expiry=2)
    # This known-boundary close releases at its own close, before global END.
    observer.rows[0].trade = replace(a, exit_reason="EXPIRED")
    b = _record(observer, "B", close=105, qty=4, margin=100, held=3, entry_fee=0, exit_fee=0, funding=0)
    result = _finish(observer, [observer.rows[0].trade, b])
    data = _summary(result)
    p = data["portfolio"]
    assert _values(p, "held_margin_hours_lo", "reserved_margin_hours", "net_usdt", "net_per_reserved_margin_hour",
                   "time_in_market_pct_lo", "held_hours_lo", "average_concurrent_exposure_lo", "peak_occupied_slots",
                   "peak_reserved_margin_usdt", "slot_utilization_pct", "reserved_margin_vs_initial_equity_pct",
                   "entry_notional_hours_lo", "executed_turnover_usdt", "turnover_over_initial_equity") == pytest.approx(
        (400, 400, 40, .1, 100, 5, 1.25, 2, 150, 62.5, 10, 1600, 1240, 1.24),
    )
    assert data["groups"]["symbol"]["B"]["reserved_margin_hours_share"] == .75
    rows = _rows(result)
    assert sum(row["net_per_reserved_margin_hour"] for row in rows) / 2 == pytest.approx(.133333333)
    # Exercise the observer with an unsupported common allocation clock.
    other = _finish(observer, [observer.rows[0].trade, b], grid=False)
    assert other.diagnostics is not None and other.diagnostics.reasons == ("unsupported_allocation_grid",)
    assert _values(_summary(other)["portfolio"], "reserved_margin_hours", "net_per_reserved_margin_hour") == (None, None)
    assert _summary(other)["support"]["reservation_supported"] == 0


def test_n13_unobserved_exit_clock_retains_financial_attribution():
    observer = DiagnosticRecorder(H)
    observer.queue("A", candle(0))
    observer.fill("A", candle(1), 1, 100, 95, None, None, 50, 0, 70)
    trade = TradeRecord("A", "LONG", H, 2 * H, 100, 95, 2, -10, 0, 0, -10, 10, -1, 1, "STOP")
    observer.close(trade, 95, 0, None, False)
    result = _finish(observer, [trade], end=2)
    (row,) = _rows(result)
    assert _values(row, "exit_clock", "trigger_kind", "held_hours", "net_per_held_margin_hour_lo", "net_usdt") == (
        "unavailable", None, None, None, -10,
    )
    summary = _summary(result)
    assert summary["support"]["unavailable_exit_clock"] == 1
    assert _values(summary["portfolio"], "held_margin_hours_lo", "time_in_market_pct_hi", "net_usdt") == (None, None, -10)


def test_n14_bad_observations_and_continuity_before_callbacks():
    trade = {"A": [candle(0), candle(1, 100, 95, 94, 100), candle(2)]}
    orders = {("A", 0): TradeIntent(Direction.LONG, 90, 140, 4)}
    result = _run(trade, orders)
    assert result.diagnostics is not None
    assert result.diagnostics.reasons == ("invalid_trade_observation",)
    (row,) = _rows(result)
    assert _values(row, "path_status", "mfe_price_lo", "mae_first_elapsed_ms_lo", "held_close_return_1",
                   "net_usdt") == ("unavailable", None, None, None, 0)

    class NeverCalled:
        def on_bar(self, *_args):
            pytest.fail("noncontiguous inputs reached the strategy")

    with pytest.raises(ValueError, match="contiguous"):
        Backtester(CONFIG, NeverCalled()).run({"A": [candle(0), candle(2)]}, capture_diagnostics=True)
    clean = {s: [candle(i) for i in range(3)] for s in ("A", "B")}
    excluded = _run(clean, orders, mode="mark", marks={"A": clean["A"][:2], "B": clean["B"]})
    assert excluded.replayed_symbols == ["B"]
    assert "A" in excluded.mark_excluded
    assert _summary(excluded)["opportunities"]["emitted"] == 0


@pytest.mark.parametrize(("expiry", "reason"), [(1, "EXPIRED"), (2, "END")])
def test_n15_warmup_horizons_and_terminal_close(expiry, reason):
    trade = {"A": [candle(-1, 100, 200, 50, 100), candle(0), candle(1, 100, 105, 97, 103)]}
    (row,) = _rows(_run(trade, {("A", 0): TradeIntent(Direction.LONG, 90, 140, expiry)},
                        start=0, risk_per_trade=.02))
    assert _values(row, "exit_reason", "exit_clock", "exit_ms_lo", "exit_ms_hi", "full_bars_observed") == (
        reason, "modeled_close", 2 * H, 2 * H, 1,
    )
    assert _values(row, "net_usdt", "mfe_price_hi", "mae_price_hi", "mfe_usdt_hi", "mae_usdt_hi",
                   "mfe_r_hi", "mae_r_hi", "held_close_return_1") == pytest.approx((6, 5, 3, 10, 6, .5, .3, .03))
    assert _values(row, "held_close_return_3", "held_close_return_6") == (None, None)


def test_horizon_support_first_tie_and_uneven_terminal_reservation():
    trade = {"A": [candle(0), candle(1, 100, 106, 96, 102), candle(2, 106, 106, 100, 103),
                   candle(3, 100, 105, 99, 104), candle(4), candle(5), candle(6, 100, 104, 99, 103)],
             "B": [candle(i) for i in range(9)]}
    (row,) = _rows(_run(trade, {("A", 0): TradeIntent(Direction.LONG, 90, 140, 10)}))
    assert _values(row, "mfe_price_lo", "mfe_first_elapsed_ms_lo", "mfe_first_elapsed_ms_hi") == (6, 0, H)
    assert _values(row, "held_close_return_1", "held_close_return_3", "held_close_return_6") == (.02, .04, .03)
    assert _values(row, "exit_ms_hi", "allocation_release_ms", "held_hours", "reservation_hours") == (7 * H, 9 * H, 6, 8)
    trade["B"] = [replace(b, open_time_ms=b.open_time_ms + 1) for b in trade["B"]]
    result = _run(trade, {("A", 0): TradeIntent(Direction.LONG, 90, 140, 10)})
    assert result.diagnostics is not None and result.diagnostics.status == "partial"
    (unavailable,) = _rows(result)
    assert _values(unavailable, "held_hours", "reservation_hours", "allocation_release_ms") == (6, None, None)


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("target", "expiry", "reason"), [
    pytest.param(None, 5, "invalid_target", id="stop-only"),
    pytest.param(140, None, "invalid_expiry", id="no-expiry"),
])
def test_b01_preserves_signal_admission(mode, target, expiry, reason):
    bars = {"A": [candle(0), candle(1)]}
    result = _run(bars, {("A", 0): TradeIntent(Direction.LONG, 95, target, expiry)}, mode=mode)
    assert result.skipped == {reason: 1}
    assert _rows(result) == []
    assert _summary(result)["opportunities"]["rejected_at_signal"] == 1


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("low", "reason"), [(94, "STOP"), (99, "END")])
def test_b01_optional_values_in_downstream_stop_or_end_fixture(monkeypatch, mode, low, reason):
    # Isolate the position contract behind the unchanged production entry validator.
    prices = partial(validate_entry_prices, require_target=False)
    monkeypatch.setattr(engine_module, "validate_trade_intent", lambda side, entry, stop, target, _expiry:
                        prices(side, entry, stop, target))
    monkeypatch.setattr(engine_module, "validate_entry_prices", prices)
    bars = {"A": [candle(0), candle(1, 100, 145, low, 101), candle(2)]}
    result = _run(bars, {("A", 0): TradeIntent(Direction.LONG, 95, None, None)}, mode=mode)
    (row,) = _rows(result)
    assert _values(row, "original_target_price", "target_distance_price", "original_max_bars") == (None, None, None)
    assert row["exit_reason"] == reason
    if reason == "END":
        assert _values(row, "held_hours", "protection_threshold_price", "trigger_observation_price") == (2, None, 100)


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("opening", "high", "low", "reason", "threshold", "observation", "reference", "executed"), [
    pytest.param(115, 116, 114, "TARGET", 110, 115, 110, 110, id="target-gap"),
    pytest.param(94, 96, 92, "STOP", 95, 94, 94, 93.06, id="stop-gap"),
    pytest.param(100, 106, 93, "STOP", 95, 93, 95, 94.05, id="stop-barrier"),
])
def test_b02_chosen_trade_trigger_threshold_observation_and_prices(
    mode, opening, high, low, reason, threshold, observation, reference, executed,
):
    bars = {"A": [candle(0), candle(1), candle(2, opening, high, low, opening)]}
    result = _run(bars, {("A", 0): TradeIntent(Direction.LONG, 95, 110, 15)}, mode=mode, slippage=.01)
    (row,) = _rows(result)
    assert _values(row, "exit_reason", "trigger_source", "trigger_kind") == (
        reason, "trade", "open_observation" if opening != 100 else "intrabar_barrier",
    )
    assert _values(row, "protection_threshold_price", "trigger_observation_price", "exit_reference_price",
                   "exit_price") == pytest.approx((threshold, observation, reference, executed))
    if mode == "trade":
        assert result.trades[0].trigger_price is None


@pytest.mark.parametrize("mode", ["trade", "mark"])
def test_n17_n18_liquidation_opening_and_adverse_trade_reference(mode):
    low = 69 if mode == "trade" else 80
    trade = {"A": [candle(0), candle(1), candle(2, 100, 110, low, 100), candle(3)]}
    marks = {"A": [candle(0), candle(1), candle(2, 100, 109, 69, 100), candle(3)]}
    opts = {"mode": mode, "marks": marks, "leverage": 3, "risk_per_trade": .07, "taker_fee": .001, "liquidation_fee": .01}
    orders = {("A", 0): TradeIntent(Direction.LONG, 65, 120, 10)}
    result = _run(trade, orders, **opts)
    base = _run(trade, orders, capture=False, **opts)
    assert replace(result, diagnostics=None) == base
    record = result.trades[0]
    (row,) = _rows(result)
    price, fees, net = (70, 1.6, -61.6) if mode == "trade" else (80, 1.8, -41.8)
    assert _values(row, "protection_threshold_price", "trigger_observation_price", "exit_reference_price",
                   "exit_price", "net_usdt") == pytest.approx((70, 69, price, price, net))
    assert (record.quantity, record.fees, result.equity_curve[-1][1]) == pytest.approx((2, fees, 1000 + net))
    assert row["trigger_source"] == mode
    if mode == "mark":
        assert (record.stress_price_only_net, record.stress_cost_only_net, record.stress_joint_net) == pytest.approx(
            (-61.6, -42.6, -62.3),
        )


@pytest.mark.parametrize("low", [95, 89])
def test_n18_a37_does_not_read_later_ranges_for_opening_size(low):
    trade = {"A": [candle(0), candle(1), candle(2, 100, 105, low, 100), candle(3)],
             "B": [candle(i) for i in range(4)]}
    marks = {s: [candle(i) for i in range(4)] for s in trade}
    funding = FundingSchedule(0, stored={
        "A": [Settlement(2 * H + 60_000, .01 if low == 89 else 0, RateSource.EXACT_SETTLEMENT, 100)],
    })
    orders = {("A", 0): TradeIntent(Direction.LONG, 90, 120, 10),
              ("B", H): TradeIntent(Direction.LONG, 65, 120, 10)}
    args = {"mode": "mark", "marks": marks, "funding": funding, "leverage": 3,
            "risk_per_trade": .07, "taker_fee": .001, "liquidation_fee": .01}
    result = _run(trade, orders, **args)
    assert replace(result, diagnostics=None) == _run(trade, orders, capture=False, **args)
    row = next(row for row in _rows(result) if row["symbol"] == "B")
    assert row["quantity"] == pytest.approx(1.99860)


def test_n17_trade_ranked_entries_keep_one_allocation_for_the_opening_batch():
    trade = {s: [candle(0), candle(1, 100, 110, 69, 100), candle(2)] for s in ("A", "B")}
    orders = {(s, 0): TradeIntent(Direction.LONG, 65, 120, 10, confidence=rank)
              for s, rank in (("A", 2), ("B", 1))}
    args = {"leverage": 3, "max_positions": 1, "risk_per_trade": .07, "taker_fee": .001, "liquidation_fee": .01}
    result = _run(trade, orders, **args)
    assert replace(result, diagnostics=None) == _run(trade, orders, capture=False, **args)
    (row,) = _rows(result)
    assert _values(row, "symbol", "exit_reason", "allocation_release_ms") == ("A", "LIQUIDATED", 2 * H)
    assert result.skipped == {"max_positions": 1}
    assert _summary(result)["opportunities"]["rejected_at_fill"] == 1


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("method", "exception", "reason"), [
    pytest.param("hold", RuntimeError, "capture_failed", id="capture"),
    pytest.param("finish", RuntimeError, "aggregation_failed", id="aggregation"),
    pytest.param("close", DiagnosticIntegrityError, "reconciliation_failed", id="trade-reconciliation"),
    pytest.param("finish", DiagnosticIntegrityError, "reconciliation_failed", id="portfolio-reconciliation"),
])
def test_b03_failure_isolation_and_repeated_runs(monkeypatch, tmp_path, mode, method, exception, reason):
    replay = Backtester(replace(CONFIG, liquidation_source=mode),
                        Scripted({("A", 0): TradeIntent(Direction.LONG, 95, 140, 2)}))
    data = {"A": [candle(0), candle(1), candle(2, 100, 106, 98, 103)]}
    history = None
    if mode == "mark":
        history = MarkHistory("1h", 0, 3 * H, {
            "A": [MarkBar(b.open_time_ms, b.open, b.high, b.low, b.close) for b in data["A"]],
        })
    expected = replay.run(data, mark_history=history)
    initial = replay.run(data, mark_history=history, capture_diagnostics=True)
    observed = []

    def fail(observer, *_args, **_kwargs):
        if method == "finish":
            assert len(observer.rows) == len(expected.trades) == 1
        observed.append(ref(observer))
        raise exception("diagnostic fixture failure")

    with monkeypatch.context() as patch:
        patch.setattr(DiagnosticRecorder, method, fail)
        failed = replay.run(data, mark_history=history, capture_diagnostics=True)
    assert replay._diagnostics is None
    (observer_ref,) = observed
    assert observer_ref() is None
    assert failed.diagnostics is not None
    assert (failed.diagnostics.status, failed.diagnostics.reasons, failed.diagnostics.rows) == (
        "unavailable", (reason,), None,
    )
    assert failed.diagnostics.summary is None
    assert replace(failed, diagnostics=None) == expected
    for result, label in ((expected, "base"), (failed, "failed")):
        output = tmp_path / label
        output.mkdir()
        publish_report(output, {"schema_version": 3}, result, {"coverage": {}}, diagnostics=result.diagnostics)
    original = json.loads((tmp_path / "base" / "manifest.json").read_text())
    degraded = json.loads((tmp_path / "failed" / "manifest.json").read_text())
    assert degraded["trade_diagnostics"]["status"] == "unavailable"
    assert degraded["artifacts"] == original["artifacts"]
    for name in original["artifacts"]:
        assert (tmp_path / "base" / name).read_bytes() == (tmp_path / "failed" / name).read_bytes()
    assert expected == replay.run(data, mark_history=history)
    assert replay._diagnostics is None
    end = replay.run(data, mark_history=history, capture_diagnostics=True)
    assert _rows(end) == _rows(initial)
    assert _summary(end) == _summary(initial)


def test_n16_b04_empty_absent_and_rejected_are_distinct(tmp_path):
    bars = {"A": [candle(0), candle(1)]}
    filled_window = _run(bars, {})
    assert _rows(filled_window) == []
    assert _values(_summary(filled_window)["portfolio"], "observation_window_ms", "slot_utilization_pct",
                   "executed_turnover_usdt", "mean_net_r", "net_per_reserved_margin_hour") == (2 * H, 0, 0, None, None)
    whole_warmup = _run(bars, {}, start=2 * H)
    assert whole_warmup.diagnostics is not None
    assert (whole_warmup.diagnostics.status, whole_warmup.diagnostics.reasons) == (
        "unavailable", ("no_executable_observations",),
    )
    too_short = _run(bars, {}, mode="mark", marks={})
    assert too_short.diagnostics is not None
    assert (too_short.diagnostics.status, too_short.diagnostics.reasons) == ("rejected", ("base_replay_rejected",))
    for case in (filled_window, whole_warmup, too_short):
        diagnostics = case.diagnostics
        assert diagnostics is not None
        folder = tmp_path / diagnostics.status
        folder.mkdir()
        publish_report(folder, {"schema_version": 3}, case if not case.insufficient_data else None,
                       {"coverage": {}}, diagnostics=diagnostics)
        doc = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        assert doc["trade_diagnostics"]["status"] == diagnostics.status
        if diagnostics.status == "complete":
            with (folder / "trade_diagnostics.csv").open(encoding="utf-8", newline="") as stream:
                assert list(csv.reader(stream)) == [list(CSV_FIELDS)]
        else:
            assert "trade_diagnostics.csv" not in doc["artifacts"] and "diagnostics.json" not in doc["artifacts"]


def test_b04_partial_publication_keeps_known_finances_and_empty_affected_fields(tmp_path):
    bars = {"A": [candle(0), candle(1, 100, 95, 94, 100)]}
    result = _run(bars, {("A", 0): TradeIntent(Direction.LONG, 90, 140, 3)})
    publish_report(tmp_path, {"schema_version": 3}, result, {"coverage": {}}, diagnostics=result.diagnostics)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    (row,) = csv.DictReader((tmp_path / "trade_diagnostics.csv").read_text(encoding="utf-8").splitlines())
    summary = json.loads((tmp_path / "diagnostics.json").read_text(encoding="utf-8"))
    assert manifest["trade_diagnostics"]["reasons"] == ["invalid_trade_observation"]
    assert manifest["trade_diagnostics"]["status"] == summary["status"] == "partial"
    assert _values(row, "mfe_price_lo", "mae_first_elapsed_ms_hi", "held_close_return_1") == ("", "", "")
    assert summary["support"]["unavailable_paths"] == 1
    assert summary["portfolio"]["net_usdt"] == 0


@pytest.mark.parametrize("mode", ["trade", "mark"])
@pytest.mark.parametrize(("high", "stop", "cash_high"), [
    pytest.param(1e308, 95, None, id="cash-and-r"),
    pytest.param(1e307, 99.99, 2e307, id="r-only"),
])
def test_r02_nonfinite_excursion_bounds_are_partial_and_serialize(tmp_path, mode, high, stop, cash_high):
    bars = {"A": [candle(0), candle(1, 100, 106, 100, 103), candle(2, 100, high, 100, 101)]}
    orders = {("A", 0): TradeIntent(Direction.LONG, stop, 140, 10)}
    risk = 2 * (100 - stop)
    settings = {"mode": mode, "risk_per_trade": risk / CONFIG.initial_equity}
    baseline = _run(bars, orders, capture=False, **settings)
    result = _run(bars, orders, **settings)
    assert replace(result, diagnostics=None) == baseline
    (trade,) = result.trades
    assert (trade.quantity, trade.entry_price, trade.exit_price, trade.net_pnl) == (2, 100, 140, 80)
    assert trade.exit_reason == "TARGET"
    assert result.equity_curve[-1][1] == 1080
    (row,) = _rows(result)
    assert result.diagnostics is not None
    assert (result.diagnostics.status, result.diagnostics.reasons) == ("partial", ("nonfinite_excursion_arithmetic",))
    assert _values(row, "mfe_price_lo", "mfe_price_hi", "mfe_usdt_lo", "mfe_usdt_hi",
                   "mfe_r_lo", "mfe_r_hi") == (6, high, 12, cash_high, 12 / risk, None)
    assert _values(row, "path_status", "path_reason", "mae_usdt_hi", "mae_r_hi", "held_close_return_1") == (
        "bounded_intrabar", "nonfinite_excursion_arithmetic", 0, 0, .03,
    )
    affected = {"mfe_r_hi": 1}
    if cash_high is None:
        affected["mfe_usdt_hi"] = 1
    summary = _summary(result)
    assert _values(summary["support"], "bounded_paths", "unavailable_paths", "accounting_verified") == (1, 0, 1)
    assert summary["support"]["nonfinite_excursion_bounds"] == affected
    assert summary["groups"]["symbol"]["A"]["support"]["nonfinite_excursion_bounds"] == affected
    assert summary["reconciliation"]["status"] == "verified"
    assert summary["portfolio"]["net_usdt"] == 80

    for label, replay in (("base", baseline), ("first", result), ("again", _run(bars, orders, **settings))):
        output = tmp_path / label
        output.mkdir()
        publish_report(output, {"schema_version": 3}, replay, {"coverage": {}}, diagnostics=replay.diagnostics)
    reports = [json.loads((tmp_path / label / "manifest.json").read_text()) for label in ("base", "first", "again")]
    base_report, first_report, repeat_report = reports
    assert first_report == repeat_report
    assert first_report["trade_diagnostics"]["status"] == "partial"
    for name in base_report["artifacts"]:
        assert (tmp_path / "base" / name).read_bytes() == (tmp_path / "first" / name).read_bytes()
    for name in ("trade_diagnostics.csv", "diagnostics.json"):
        assert (tmp_path / "first" / name).read_bytes() == (tmp_path / "again" / name).read_bytes()
    (serialized,) = csv.DictReader((tmp_path / "first" / "trade_diagnostics.csv").read_text().splitlines())
    for name in affected:
        assert serialized[name] == ""
    assert isfinite(float(serialized["mfe_price_hi"]))
    sidecar = json.loads((tmp_path / "first" / "diagnostics.json").read_text())
    assert sidecar["support"]["nonfinite_excursion_bounds"] == affected
    json.dumps(sidecar, allow_nan=False)


async def test_cli_diagnostics_require_an_output_directory_before_replay(monkeypatch):
    def forbidden():
        pytest.fail("CLI continued to database setup without a diagnostics output directory")

    monkeypatch.setattr("tools.run_backtest.get_config", forbidden)
    arguments = build_parser().parse_args(["--start", "2025-01-01", "--liquidation-source", "trade",
                                          "--trade-diagnostics"])
    assert await run(arguments) == 1


def test_n19_interim_equity_is_separate_from_terminal_ledger():
    bars = {"A": [candle(0), candle(1, 100, 100, 98, 98), candle(2)]}
    result = _run(
        bars, {("A", 0): TradeIntent(Direction.LONG, 95, 140, 2)}, taker_fee=.015,
    )
    assert result.equity_curve[2] == (2 * H, 993)
    assert _summary(result)["reconciliation"]["residual_usdt"] == 0
