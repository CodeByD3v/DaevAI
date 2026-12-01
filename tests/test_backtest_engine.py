"""Backtest engine: fill model, exits, costs, funding, liquidation, limits, determinism."""

from __future__ import annotations

import pytest

from backtest.engine import Backtester
from backtest.funding import FundingSchedule
from backtest.models import HOUR_MS, BacktestConfig
from shared.models import Direction
from strategy.base import Bar, BarContinuityError, TradeIntent

H = HOUR_MS
T0 = 1  # 1 ms after the funding grid so no settlement lands inside a bar by accident


def bar(i: int, o: float, h: float, low: float, c: float) -> Bar:
    return Bar(T0 + i * H, o, h, low, c, 1000.0)


def flat(i: int, price: float = 100.0) -> Bar:
    return bar(i, price, price, price, price)


class Scripted:
    """Emits the given intent when it sees the bar with the given index."""

    name = "scripted"

    def __init__(self, script: dict[tuple[str, int], TradeIntent]) -> None:
        self.script = script

    def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
        return self.script.get((symbol, (b.open_time_ms - T0) // H))


def cfg(**kw: float) -> BacktestConfig:
    base = {"slippage": 0.0, "taker_fee": 0.0, "maker_fee": 0.0, "assumed_funding_8h": 0.0, "leverage": 5.0}
    base.update(kw)
    return BacktestConfig(**base)  # type: ignore[arg-type]


def long_intent(stop: float = 95.0, target: float | None = 110.0, max_bars: int | None = 120, conf: float = 1.0):
    return TradeIntent(Direction.LONG, stop, target, max_bars, conf)


def short_intent(stop: float = 105.0, target: float | None = 90.0, max_bars: int | None = 120):
    return TradeIntent(Direction.SHORT, stop, target, max_bars)


def run(bars, script, config=None, funding=None):
    return Backtester(config or cfg(), Scripted(script), funding).run({"AAAUSDT": bars})


def test_entry_fills_at_next_open_not_signal_bar():
    bars = [bar(0, 100, 100, 100, 100), bar(1, 101, 101, 101, 101), flat(2, 101), flat(3, 101)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=90, target=1_000.0)})
    t = r.trades[0]
    assert t.entry_price == 101.0 and t.entry_time_ms == T0 + H
    assert t.exit_reason == "END"


def test_slippage_and_fees_arithmetic():
    c = cfg(slippage=0.001, taker_fee=0.0005, maker_fee=0.0002)
    bars = [flat(0), flat(1), bar(2, 100, 120, 100, 120), flat(3)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=95, target=110)}, c)
    t = r.trades[0]
    entry = 100 * 1.001
    assert t.entry_price == pytest.approx(entry)
    assert t.exit_reason == "TARGET" and t.exit_price == 110.0  # limit: no slippage
    fees = 0.0005 * t.quantity * entry + 0.0002 * t.quantity * 110
    assert t.fees == pytest.approx(fees)
    assert t.net_pnl == pytest.approx((110 - entry) * t.quantity - fees)
    assert r.equity_curve[-1][1] == pytest.approx(10_000 + t.net_pnl)


def test_position_sized_to_risk():
    bars = [flat(0), flat(1), flat(2)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=95, target=1_000.0)}, cfg(leverage=20.0))
    t = r.trades[0]
    assert t.risk_amount == pytest.approx(100.0)  # 1% of 10 000
    assert t.quantity == pytest.approx(100.0 / 5.0)


def test_target_needs_price_through_not_touch():
    touch = [flat(0), flat(1), bar(2, 100, 110, 100, 105), flat(3)]
    r = run(touch, {("AAAUSDT", 0): long_intent()})
    assert r.trades[0].exit_reason == "END"
    r2 = run(touch, {("AAAUSDT", 0): long_intent()}, cfg(target_must_trade_through=False))
    assert r2.trades[0].exit_reason == "TARGET"


def test_stop_wins_when_bar_touches_both():
    bars = [flat(0), flat(1), bar(2, 100, 120, 90, 100), flat(3)]
    r = run(bars, {("AAAUSDT", 0): long_intent()})
    assert r.trades[0].exit_reason == "STOP" and r.trades[0].exit_price == 95.0


def test_gap_through_stop_fills_at_open():
    bars = [flat(0), flat(1), bar(2, 90, 92, 88, 91), flat(3, 91)]
    r = run(bars, {("AAAUSDT", 0): long_intent()})
    assert r.trades[0].exit_reason == "STOP" and r.trades[0].exit_price == 90.0


def test_gap_through_target_fills_at_the_target_not_the_better_open():
    bars = [flat(0), flat(1), bar(2, 115, 118, 114, 116), flat(3, 116)]
    r = run(bars, {("AAAUSDT", 0): long_intent()})
    assert r.trades[0].exit_reason == "TARGET" and r.trades[0].exit_price == 110.0


def test_short_target_and_stop():
    bars = [flat(0), flat(1), bar(2, 100, 100, 85, 88), flat(3)]
    r = run(bars, {("AAAUSDT", 0): short_intent()})
    t = r.trades[0]
    assert t.direction == "SHORT" and t.exit_reason == "TARGET" and t.net_pnl > 0
    bars2 = [flat(0), flat(1), bar(2, 100, 108, 99, 107), flat(3)]
    r2 = run(bars2, {("AAAUSDT", 0): short_intent()})
    assert r2.trades[0].exit_reason == "STOP" and r2.trades[0].net_pnl < 0


def test_stop_out_loses_about_one_r():
    bars = [flat(0), flat(1), bar(2, 100, 100, 94, 96), flat(3)]
    r = run(bars, {("AAAUSDT", 0): long_intent()})
    assert r.trades[0].r_multiple == pytest.approx(-1.0)


def test_expiry_closes_at_bar_close():
    bars = [flat(0), flat(1, 100), bar(2, 100, 101, 99, 100.5), bar(3, 100.5, 101, 99, 100.8), flat(4)]
    r = run(bars, {("AAAUSDT", 0): long_intent(max_bars=2)})
    t = r.trades[0]
    assert t.exit_reason == "EXPIRED" and t.bars_held == 2 and t.exit_price == pytest.approx(100.5)


def test_invalid_stop_and_target_are_skipped():
    bars = [flat(0), flat(1), flat(2)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=101)})
    assert not r.trades and r.skipped == {"invalid_stop": 1}
    r = run(bars, {("AAAUSDT", 0): long_intent(target=99)})
    assert not r.trades and r.skipped == {"invalid_target": 1}


def test_intent_on_last_bar_has_no_next_bar():
    r = run([flat(0), flat(1)], {("AAAUSDT", 1): long_intent()})
    assert not r.trades and r.skipped == {"no_next_bar": 1}


def test_one_position_per_symbol():
    bars = [flat(i) for i in range(6)]
    script = {("AAAUSDT", 0): long_intent(stop=90, target=1_000.0), ("AAAUSDT", 2): long_intent(stop=90, target=1_000.0)}
    r = run(bars, script)
    assert len(r.trades) == 1 and r.skipped == {"position_open": 1}


def test_max_positions_and_confidence_ranking():
    syms = ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    bars = {s: [flat(0), flat(1), flat(2)] for s in syms}

    class Strat:
        name = "s"

        def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
            if b.open_time_ms != T0:
                return None
            conf = {"AAAUSDT": 0.1, "BBBUSDT": 0.9, "CCCUSDT": 0.5}[symbol]
            return long_intent(stop=90, target=1_000.0, conf=conf)

    r = Backtester(cfg(max_positions=2), Strat()).run(bars)  # type: ignore[arg-type]
    assert sorted(t.symbol for t in r.trades) == ["BBBUSDT", "CCCUSDT"]
    assert r.skipped == {"max_positions": 1}


def test_margin_limit_scales_position_down():
    bars = [flat(0), flat(1), flat(2)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=99.9, target=1_000.0)}, cfg(leverage=1.0))
    t = r.trades[0]
    assert t.quantity * t.entry_price <= 10_000  # cannot exceed equity at 1x
    assert t.risk_amount < 100.0


def test_liquidation_caps_loss_at_margin():
    c = cfg(leverage=10.0, liquidation_fee=0.005, risk_per_trade=0.5)
    bars = [flat(0), flat(1), bar(2, 100, 100, 89, 90), flat(3, 90)]
    r = run(bars, {("AAAUSDT", 0): long_intent(stop=50, target=1_000.0)}, c)
    t = r.trades[0]
    margin = t.quantity * t.entry_price / 10.0
    assert t.exit_reason == "LIQUIDATED"
    assert t.exit_price == pytest.approx(100 * (1 - (0.1 - 0.005)))
    assert t.net_pnl >= -margin - 1e-9
    assert r.equity_curve[-1][1] == pytest.approx(10_000 + t.net_pnl)


def test_funding_assumed_and_stored_are_counted_and_charged():
    start = 7 * H + 1  # settlement at 8 h falls inside the bar that starts at 7 h
    bars = [Bar(start - 2 * H + i * H, 100, 100, 100, 100, 1.0) for i in range(5)]
    script = {("AAAUSDT", 0): long_intent(stop=90, target=1_000.0)}

    class S(Scripted):
        def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
            return self.script.get((symbol, (b.open_time_ms - bars[0].open_time_ms) // H))

    c = cfg(assumed_funding_8h=0.0001)
    r = Backtester(c, S(script)).run({"AAAUSDT": bars})
    t = r.trades[0]
    assert r.funding_assumed >= 1 and r.funding_actual == 0
    assert t.funding == pytest.approx(r.funding_assumed * 0.0001 * t.quantity * 100)
    assert t.net_pnl == pytest.approx(-t.funding)

    stored = {"AAAUSDT": [(8 * H, 0.001)]}
    r2 = Backtester(c, S(script), FundingSchedule(0.0001, 8 * H, stored)).run({"AAAUSDT": bars})
    assert r2.funding_actual == 1


def test_short_receives_positive_funding():
    bars = [Bar(H - 1 + i * H, 100, 100, 100, 100, 1.0) for i in range(12)]

    class S(Scripted):
        def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
            return short_intent(stop=110, target=1.0) if b is bars[0] else None

    r = Backtester(cfg(assumed_funding_8h=0.0001), S({})).run({"AAAUSDT": bars})
    assert r.trades[0].funding < 0 and r.trades[0].net_pnl > 0


def test_data_gap_fails_closed_before_reporting_research_results():
    bars = [flat(0), flat(1), flat(4), flat(5)]
    with pytest.raises(BarContinuityError, match="non-contiguous bars"):
        run(bars, {})


def test_deterministic():
    bars = {s: [bar(i, 100 + i % 3, 103, 97, 100 + (i * 7) % 5) for i in range(40)] for s in ("AAAUSDT", "BBBUSDT")}

    class S:
        name = "s"

        def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
            return long_intent(stop=b.close - 3, target=b.close + 4, max_bars=5) if int(b.open_time_ms // H) % 4 == 0 else None

    a = Backtester(cfg(), S()).run(bars)  # type: ignore[arg-type]
    b = Backtester(cfg(), S()).run(bars)  # type: ignore[arg-type]
    assert a.trades == b.trades and a.equity_curve == b.equity_curve and a.trades


def test_config_validation():
    with pytest.raises(ValueError):
        BacktestConfig(timeframe="2h")
    with pytest.raises(ValueError):
        BacktestConfig(leverage=0.5)
    with pytest.raises(ValueError):
        BacktestConfig(risk_per_trade=0.9)


def test_funding_charged_per_symbol_with_own_stored_rates():
    start = 7 * H + 1
    bars = {s: [Bar(start - 2 * H + i * H, 100, 100, 100, 100, 1.0) for i in range(5)] for s in ("AAAUSDT", "BBBUSDT")}
    first = start - 2 * H

    class Both:
        name = "both"

        def on_bar(self, symbol: str, b: Bar) -> TradeIntent | None:
            return long_intent(stop=90, target=1_000.0) if b.open_time_ms == first else None

    stored = {"AAAUSDT": [(8 * H, 0.001)], "BBBUSDT": [(8 * H, 0.003)]}
    r = Backtester(cfg(assumed_funding_8h=0.0), Both(), FundingSchedule(0.0, 8 * H, stored)).run(bars)  # type: ignore[arg-type]
    by = {t.symbol: t for t in r.trades}
    assert r.funding_actual == 2
    assert by["AAAUSDT"].funding == pytest.approx(0.001 * by["AAAUSDT"].quantity * 100)
    assert by["BBBUSDT"].funding == pytest.approx(0.003 * by["BBBUSDT"].quantity * 100)


def test_end_to_end_ema_strategy_through_backtester_and_metrics():
    from backtest.metrics import compute_metrics
    from strategy.ema_cross import EmaCrossStrategy

    closes = [100.0] * 10 + [100 + 2 * i for i in range(1, 12)] + [122 - 3 * i for i in range(1, 25)] + [50 + i for i in range(20)]
    bars = {"AAAUSDT": [bar(i, c, c + 1, c - 1, c) for i, c in enumerate(closes)]}
    strat = EmaCrossStrategy(fast=3, slow=6, atr_period=3, max_bars=10)
    r = Backtester(cfg(slippage=0.0005, taker_fee=0.0005, maker_fee=0.0002), strat).run(bars)
    m = compute_metrics(r)
    assert r.signals > 0 and m["trades"] == len(r.trades) > 0
    assert m["final_equity"] == pytest.approx(r.equity_curve[-1][1])
    assert m["final_equity"] == pytest.approx(10_000 + sum(t.net_pnl for t in r.trades))
    assert m["strategy"] == "ema_cross"


def test_engine_refuses_a_discontinuous_verified_series():
    from strategy.base import BarContinuityError

    # bars 0,1 then a hole (2 and 3 missing) then 4,5 are not a verified series.
    bars = [flat(0), flat(1), flat(4), flat(5)]
    with pytest.raises(BarContinuityError, match="non-contiguous"):
        run(bars, {("AAAUSDT", 1): long_intent(stop=90, target=1_000.0)})


def test_intent_still_fills_when_the_data_is_contiguous():
    bars = [flat(0), flat(1), flat(2), flat(3)]
    r = run(bars, {("AAAUSDT", 1): long_intent(stop=90, target=1_000.0)})
    assert len(r.trades) == 1 and r.trades[0].entry_time_ms == T0 + 2 * H
