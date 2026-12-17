"""P1-A end-to-end synthetic replay and independent cash expectations."""

from dataclasses import replace

import pytest

from backtest.engine import Backtester
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory, MarkHistoryError
from backtest.metrics import liquidation_diagnostics
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from shared.models import Direction
from strategy.base import Bar, TradeIntent


def candle(i, o=100.0, high=100.0, low=100.0, close=100.0):
    return Bar(i * H, o, high, low, close, 1000.0)


class Scripted:
    name = "P1-A fixture"

    def __init__(self, orders):
        self.orders = orders

    def on_bar(self, symbol, bar):
        return self.orders.get((symbol, bar.open_time_ms))


def intent(side=Direction.LONG, stop=None, priority=1):
    long = side is Direction.LONG
    return TradeIntent(side, stop if stop is not None else (65 if long else 135),
                       120 if long else 80, 10, confidence=float(priority))


def replay(trade, mark, orders, *, funding=None, **settings):
    config = BacktestConfig(
        **({"initial_equity": 1000.0, "risk_per_trade": .07, "leverage": 3.0,
            "maintenance_margin": 1 / 30, "taker_fee": .001, "maker_fee": .0005,
            "liquidation_fee": .01, "assumed_funding_8h": 0.0, "slippage": 0.0} | settings)
    )
    history = MarkHistory(
        "1h", 0, max(row.open_time_ms for bars in trade.values() for row in bars) + H,
        {symbol: [MarkBar(row.open_time_ms, row.open, row.high, row.low, row.close)
                  for row in candles] for symbol, candles in mark.items()},
    )
    return Backtester(replace(config, liquidation_source="mark"), Scripted(orders), funding).run(
        trade, mark_history=history,
    )


@pytest.mark.parametrize(
    ("side", "trade_ohlc", "mark_ohlc", "reason", "price", "fees", "balance"),
    [
        pytest.param(Direction.LONG, (100,110,80,100), (100,109,69,100),
                     "LIQUIDATED", 80, 1.80, 958.20, id="A02"),
        pytest.param(Direction.LONG, (100,110,69,100), (100,109,80,100),
                     "END", 100, .40, 999.60, id="A03"),
        pytest.param(Direction.SHORT, (100,120,90,100), (100,131,91,100),
                     "LIQUIDATED", 120, 2.60, 957.40, id="A17"),
        pytest.param(Direction.SHORT, (100,131,90,100), (100,120,91,100),
                     "END", 100, .40, 999.60, id="A18"),
    ],
)
def test_liquidation_uses_mark_crossing(side, trade_ohlc, mark_ohlc, reason, price, fees, balance):
    trade = [candle(0), candle(1), candle(2, *trade_ohlc), candle(3)]
    marks = [candle(0), candle(1), candle(2, *mark_ohlc), candle(3)]
    result = replay({"A": trade}, {"A": marks}, {("A", 0): intent(side)})
    record, = result.trades
    assert result.config.liquidation_source == "mark"
    assert record.exit_reason == reason
    assert record.quantity == pytest.approx(2)
    assert (record.exit_price, record.execution_reference, record.fees) == pytest.approx((price, price, fees))
    assert record.funding == 0 and record.risk_amount == pytest.approx(70)
    assert record.r_multiple == pytest.approx((balance - 1000) / 70)
    if reason == "LIQUIDATED":
        assert (record.trigger_source, record.trigger_kind) == ("mark", "intrabar_barrier")
        assert (record.exit_interval_start_ms, record.exit_interval_end_ms) == (2 * H, 3 * H)
        assert record.trigger_price == pytest.approx(70 if side is Direction.LONG else 130)
    else:
        assert record.exit_boundary_ms == 4 * H
        assert result.equity_curve[-2][1] == pytest.approx(999.80)
    assert result.equity_curve[-1][1] == pytest.approx(balance)


@pytest.mark.parametrize(
    ("side", "stop_a", "stop_b", "slip", "quantity", "balance"),
    [
        (Direction.LONG, 65, 65, 0, 1.99560, 997.40088),
        (Direction.SHORT, 135, 135, 0, 1.99560, 997.40088),
        (Direction.LONG, 97, 99, 0, 5.83770, 973.1657933333333),
        (Direction.LONG, 66, 66, .01, 1.991596, 991.4164888),
    ],
)
def test_new_open_liquidation_debits_later_eligible_entry(side, stop_a, stop_b, slip, quantity, balance):
    mark_open = 69 if side is Direction.LONG else 131
    marks = {"A": [candle(0), candle(1, mark_open, max(100, mark_open), min(100, mark_open)), candle(2)],
             "B": [candle(i) for i in range(3)]}
    orders = {("A", 0): intent(side, stop_a, 2), ("B", 0): intent(side, stop_b)}
    trade = {symbol: [candle(i) for i in range(3)] for symbol in marks}
    result = replay(trade, marks, orders, max_positions=2, slippage=slip)
    a, b = result.trades
    assert (a.symbol, a.exit_reason, b.symbol) == ("A", "LIQUIDATED", "B")
    assert b.quantity == pytest.approx(quantity)
    assert result.equity_curve[-1][1] == pytest.approx(balance)
    assert sum(record.net_pnl for record in result.trades) == pytest.approx(balance - 1000)
    assert a.fees == pytest.approx(a.quantity * (a.entry_price * .001 + 100 * .01))
    assert a.funding == 0


def test_later_range_cannot_change_opening_quantity():
    sizes = []
    for low in (95, 89):
        trade = {"A": [candle(0), candle(1), candle(2, 100, 105, low, 100), candle(3)],
                 "B": [candle(i) for i in range(4)]}
        marks = {symbol: [candle(i) for i in range(4)] for symbol in trade}
        funding = FundingSchedule(0, stored={"A": [Settlement(
            2 * H + 60_000, .01 if low == 89 else 0, RateSource.EXACT_SETTLEMENT, 100)]})
        result = replay(trade, marks, {("A", 0): intent(stop=90), ("B", H): intent()}, funding=funding)
        sizes.append(next(record.quantity for record in result.trades if record.symbol == "B"))
    assert sizes == pytest.approx([1.99860, 1.99860])


@pytest.mark.parametrize(
    ("side", "trade_open", "mark_open", "raw", "price_only", "fee_only", "joint"),
    [
        (Direction.LONG, 120.0, 69.0, 37.40, -63.58, 36.20, -64.27),
        (Direction.SHORT, 80.0, 131.0, 38.20, -64.82, 37.40, -66.13),
    ],
)
def test_open_all_eligible_exits_compare_raw_cash_and_stress_is_unbooked(
    side, trade_open, mark_open, raw, price_only, fee_only, joint,
):
    trade = {"A": [candle(0), candle(1), candle(2, trade_open, 125, 64), candle(3)]}
    marks = {"A": [candle(0), candle(1), candle(2, mark_open, max(mark_open, 100), min(mark_open, 100)), candle(3)]}
    result = replay(trade, marks, {("A", 0): intent(side)})
    record, = result.trades
    assert (record.exit_reason, record.trigger_kind, record.competing_exits) == (
        "LIQUIDATED", "open_observation", ("LIQUIDATED", "TARGET"),
    )
    assert record.exit_boundary_ms == 2 * H and record.exit_time_ms == 3 * H
    assert record.execution_reference == trade_open and record.trigger_price == mark_open
    assert record.mark_to_trade_delta == trade_open - mark_open
    assert record.net_pnl == pytest.approx(raw)
    assert result.equity_curve[-1][1] == pytest.approx(1000 + raw)
    assert (record.stress_price_only_net, record.stress_cost_only_net, record.stress_joint_net) == pytest.approx(
        (price_only, fee_only, joint),
    )
    assert liquidation_diagnostics(result)["research_screen"]["status"] == "blocked_unverified_liquidation_profit"


def test_known_open_exit_uses_boundary_funding_once_and_no_later_funding():
    funding = FundingSchedule(0, stored={"A": [
        Settlement(2 * H, .001, RateSource.EXACT_SETTLEMENT, 91),
        Settlement(2 * H + 60_000, -.002, RateSource.EXACT_SETTLEMENT, 95),
    ]})
    trade = {"A": [candle(0), candle(1), candle(2, 90, 100, 64, 100), candle(3)]}
    mark = {"A": [candle(0), candle(1), candle(2, 69, 95, 68, 90), candle(3)]}
    result = replay(trade, mark, {("A", 0): intent()}, funding=funding)
    record, = result.trades
    assert record.exit_reason == "LIQUIDATED" and record.exit_boundary_ms == 2 * H
    assert record.funding == pytest.approx(.182)
    assert result.funding_actual == 1
    assert result.equity_curve[-1][1] == pytest.approx(977.818)


def test_immediate_liquidation_still_reserves_slot():
    orders = {("A", 0): intent(priority=2), ("B", 0): intent()}
    trade = {symbol: [candle(i) for i in range(3)] for symbol in ("A", "B")}
    marks = dict(trade, A=[candle(0), candle(1, 69, 100, 69, 100), candle(2)])
    result = replay(trade, marks, orders, max_positions=1)
    record, = result.trades
    assert record.symbol == "A" and record.exit_reason == "LIQUIDATED"
    assert result.skipped["max_positions"] == 1
    assert result.equity_curve[-1][1] == pytest.approx(997.80)


@pytest.mark.parametrize(("opening", "quantity"), [(94, 1.91460), (106, 1.99860)])
def test_carried_trade_open_reduces_budget_only_on_adverse_gap(opening, quantity):
    trade = {"A": [candle(0), candle(1), candle(2, opening, 110, 92, 100), candle(3)],
             "B": [candle(i) for i in range(4)]}
    marks = {symbol: [candle(i) for i in range(4)] for symbol in trade}
    result = replay(trade, marks, {("A", 0): intent(stop=90), ("B", H): intent()})
    assert next(record.quantity for record in result.trades if record.symbol == "B") == pytest.approx(quantity)


def test_known_opening_slippage_debits_next_entry_without_immediate_liquidation():
    trade = {symbol: [candle(i) for i in range(3)] for symbol in ("A", "B")}
    orders = {("A", 0): intent(stop=66, priority=2), ("B", 0): intent(stop=66)}
    result = replay(trade, trade, orders, max_positions=2, slippage=.01)
    assert next(record.quantity for record in result.trades if record.symbol == "B") == pytest.approx(1.995596)
    assert result.equity_curve[-1][1] == pytest.approx(991.2096888)


@pytest.mark.parametrize(
    ("rate", "settlement_mark"),
    [(float("nan"), 100), (float("inf"), 100), (.01, float("nan")), (.01, 0)],
)
def test_invalid_settlement_never_reaches_strategy_callbacks(rate, settlement_mark):
    class NoCallback:
        name = "unreachable"

        def on_bar(self, symbol, bar):
            pytest.fail("invalid funding reached the strategy")

    schedule = FundingSchedule(0, strict=True, stored={"A": [
        Settlement(H, rate, RateSource.EXACT_SETTLEMENT, settlement_mark),
    ]})
    engine = Backtester(
        BacktestConfig(liquidation_source="mark", funding_mode="strict"), NoCallback(), schedule,
    )
    with pytest.raises(MarkHistoryError, match="invalid funding"):
        engine.run({"A": [candle(0)]}, mark_history=MarkHistory("1h", 0, H, {"A": [MarkBar(0, 100, 100, 100, 100)]}))


@pytest.mark.parametrize("interval", [0, -1])
def test_nonpositive_assumed_funding_interval_is_rejected(interval):
    with pytest.raises(ValueError, match="usable margin and cost"):
        BacktestConfig(liquidation_source="mark", funding_interval_ms=interval)
