"""Metrics on hand-built results, plus funding and EMA strategy unit tests."""

from __future__ import annotations

import math

import pytest

from backtest.funding import FundingSchedule, settled_rates
from backtest.metrics import compute_metrics, max_drawdown
from backtest.models import HOUR_MS, BacktestConfig, BacktestResult, TradeRecord
from shared.models import Direction
from strategy.base import Bar
from strategy.ema_cross import EmaCrossStrategy

DAY = 86_400_000


def trade(net: float, risk: float = 100.0, reason: str = "TARGET", direction: str = "LONG", t0: int = 0, t1: int = DAY) -> TradeRecord:
    return TradeRecord("AAAUSDT", direction, t0, t1, 100.0, 101.0, 1.0, net + 1, 1.0, 0.0, net, risk, net / risk, 3, reason)


def result(trades: list[TradeRecord], curve: list[tuple[int, float]]) -> BacktestResult:
    return BacktestResult(BacktestConfig(), "x", trades, curve, signals=len(trades), symbols=1, bars=10)


def test_max_drawdown():
    assert max_drawdown([100, 120, 90, 130, 117]) == pytest.approx(0.25)
    assert max_drawdown([100, 110, 120]) == 0.0


def test_compute_metrics_on_known_trades():
    trades = [trade(200), trade(-100, reason="STOP"), trade(100), trade(-50, reason="STOP", direction="SHORT")]
    curve = [(0, 10_000.0), (DAY, 10_200.0), (2 * DAY, 10_100.0), (3 * DAY, 10_200.0), (4 * DAY, 10_150.0)]
    m = compute_metrics(result(trades, curve))
    assert m["trades"] == 4
    assert m["win_rate_pct"] == pytest.approx(50.0)
    assert m["profit_factor"] == pytest.approx(300 / 150)
    assert m["final_equity"] == pytest.approx(10_150.0)
    assert m["total_return_pct"] == pytest.approx(1.5)
    assert m["avg_r"] == pytest.approx((2 - 1 + 1 - 0.5) / 4)
    assert m["by_exit_reason"]["STOP"]["trades"] == 2
    assert m["by_direction"]["SHORT"]["trades"] == 1


def test_no_trades_does_not_crash():
    m = compute_metrics(result([], [(0, 10_000.0), (DAY, 10_000.0)]))
    assert m["trades"] == 0 and m["final_equity"] == 10_000.0


def test_profit_factor_infinite_without_losses():
    m = compute_metrics(result([trade(10)], [(0, 10_000.0), (DAY, 10_010.0)]))
    assert math.isinf(m["profit_factor"])


def test_settled_rates_rebuilds_previous_settlement():
    rows = [("A", 16 * HOUR_MS, 0.0002), ("A", 24 * HOUR_MS, 0.0003), ("A", 40 * HOUR_MS, 0.0005)]
    out = settled_rates(rows)["A"]
    assert (16 * HOUR_MS, 0.0003) in out      # row at 24h carries the rate that settled at 16h
    assert (8 * HOUR_MS, 0.0002) in out       # first row: assume an 8h period
    assert (32 * HOUR_MS, 0.0005) in out      # gap of 16h: fall back to t - 8h


def test_funding_schedule_stored_overrides_assumed():
    f = FundingSchedule(0.0001, 8 * HOUR_MS, {"A": [(8 * HOUR_MS, 0.002)]})
    s = f.settlements("A", 0, 24 * HOUR_MS)
    assert s == [(8 * HOUR_MS, 0.002, True), (16 * HOUR_MS, 0.0001, False), (24 * HOUR_MS, 0.0001, False)]
    assert f.settlements("A", 8 * HOUR_MS, 8 * HOUR_MS) == []


def _feed(strategy: EmaCrossStrategy, closes: list[float]):
    out = []
    for i, c in enumerate(closes):
        out.append(strategy.on_bar("A", Bar(i * HOUR_MS, c, c + 1, c - 1, c, 1.0)))
    return out


def test_ema_cross_long_then_short_with_atr_levels():
    s = EmaCrossStrategy(fast=3, slow=6, atr_period=3)
    closes = [100.0] * 10 + [100 + 2 * i for i in range(1, 12)] + [122 - 3 * i for i in range(1, 25)]
    intents = [(i, x) for i, x in enumerate(_feed(s, closes)) if x]
    dirs = [x.direction for _, x in intents]
    assert Direction.LONG in dirs and Direction.SHORT in dirs and dirs.index(Direction.LONG) < dirs.index(Direction.SHORT)
    i, long_i = next((i, x) for i, x in intents if x.direction is Direction.LONG)
    assert long_i.stop_loss < closes[i] < long_i.take_profit  # type: ignore[operator]
    assert (closes[i] - long_i.stop_loss) / 2.0 == pytest.approx((long_i.take_profit - closes[i]) / 3.0)  # type: ignore[operator]


def test_ema_cross_silent_during_warmup_and_on_flat_prices():
    s = EmaCrossStrategy(fast=3, slow=6, atr_period=3)
    assert all(x is None for x in _feed(s, [100.0] * 30))


def test_ema_cross_symbols_are_independent():
    s = EmaCrossStrategy(fast=3, slow=6, atr_period=3)
    for i in range(10):
        s.on_bar("A", Bar(i, 100, 101, 99, 100, 1.0))
    assert s.on_bar("B", Bar(0, 5, 6, 4, 5, 1.0)) is None  # B starts its own warmup


def test_ema_cross_validates_parameters():
    with pytest.raises(ValueError):
        EmaCrossStrategy(fast=10, slow=5)
    with pytest.raises(ValueError):
        EmaCrossStrategy(stop_atr=0)


def test_buy_and_hold_benchmark():
    from backtest.metrics import buy_and_hold

    def mk(prices: list[float]) -> list[Bar]:
        return [Bar(i * HOUR_MS, p, p, p, p, 1.0) for i, p in enumerate(prices)]

    bars = {"BTCUSDT": mk([100, 110, 150]), "ETHUSDT": mk([100, 90, 50])}
    out = buy_and_hold(bars)
    assert out["btc_pct"] == pytest.approx(50.0)
    assert out["equal_weight_pct"] == pytest.approx(0.0)
    # warm-up bars before start_ms are excluded: bought at the open of the first bar at/after the start
    later = buy_and_hold(bars, start_ms=1 * HOUR_MS)
    assert later["btc_pct"] == pytest.approx((150 / 110 - 1) * 100)
    assert buy_and_hold({}) == {"equal_weight_pct": None, "btc_pct": None}
    assert buy_and_hold({"X": mk([10, 20])})["btc_pct"] is None