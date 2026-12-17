"""Retained P1-A scenario assertions from the acceptance matrix."""

from dataclasses import replace

import pytest

from backtest.engine import Backtester
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory, MarkHistoryError, _QualifiedMarks
from backtest.metrics import liquidation_diagnostics
from backtest.models import HOUR_MS as H
from backtest.models import BacktestConfig
from shared.models import Direction
from tests.test_backtest_mark_liquidation import Scripted, candle, intent, replay

F = (100, 100, 100, 100)
N = (100, 110, 80, 100)
M = (100, 109, 80, 100)
D = (100, 109, 69, 100)
GAP_MARK = (69, 95, 68, 90)


@pytest.mark.parametrize(
    ("trade_ohlc", "mark_ohlc", "stop", "settings", "exit_bar", "reason", "trigger", "reference", "fill", "fees",
     "balance", "contenders"),
    [
        pytest.param(N, M, 65, {}, 2, "END", "bar_close", 100, 100, .40, 999.60, (), id="A01"),
        pytest.param((100,110,64,100), M, 65, {}, 2, "STOP", "intrabar_barrier", 65, 65, .33,
                     929.67, (), id="A04"),
        pytest.param((100,121,80,100), M, 65, {}, 2, "TARGET", "intrabar_barrier", 120, 120, .32,
                     1039.68, (), id="A05"),
        pytest.param((100,120,80,100), M, 65, {}, 2, "END", "bar_close", 100, 100, .40,
                     999.60, (), id="A06-through"),
        pytest.param((100,120,80,100), M, 65, {"target_must_trade_through": False}, 2,
                     "TARGET", "intrabar_barrier", 120, 120, .32, 1039.68, (), id="A06-touch"),
        pytest.param(N, (100,109,70,100), 65, {}, 2, "LIQUIDATED", "intrabar_barrier", 80, 80, 1.80,
                     958.20, (), id="A07"),
        pytest.param((100,111,64,100), D, 65, {}, 2, "STOP", "intrabar_barrier", 65, 65, .33, 929.67,
                     ("LIQUIDATED", "STOP"), id="A08"),
        pytest.param(N, D, 85, {"risk_per_trade": .03}, 2, "LIQUIDATED", "intrabar_barrier", 80, 80, 1.80,
                     958.20, ("LIQUIDATED", "STOP"), id="A09"),
        pytest.param((100,124,80,100), D, 65, {}, 2, "LIQUIDATED", "intrabar_barrier", 80, 80, 1.80,
                     958.20, ("LIQUIDATED", "TARGET"), id="A10"),
        pytest.param((100,125,64,100), M, 65, {}, 2, "STOP", "intrabar_barrier", 65, 65, .33, 929.67,
                     ("STOP", "TARGET"), id="A11"),
        pytest.param((90,100,64,85), (69,90,68,85), 65, {}, 2, "LIQUIDATED", "open_observation", 90, 90, 2.00,
                     978.00, (), id="A12"),
        pytest.param((60,100,59,85), M, 65, {}, 2, "STOP", "open_observation", 60, 60, .32, 919.68, (), id="A13"),
        pytest.param((121,125,64,100), D, 65, {}, 2, "TARGET", "open_observation", 120, 120, .32,
                     1039.68, (), id="A14"),
        pytest.param((120,125,64,100), D, 65, {}, 2, "TARGET", "open_observation", 120, 120, .32,
                     1039.68, (), id="T1-resting-target-opening-equality"),
        pytest.param(N, (69,95,68,90), 65, {}, 1, "LIQUIDATED", "open_observation", 100, 100, 2.20,
                     997.80, (), id="A15"),
        pytest.param(N, D, 65, {}, 1, "LIQUIDATED", "intrabar_barrier", 80, 80, 1.80, 958.20, (), id="A16"),
        pytest.param((60,100,59,85), GAP_MARK, 65, {}, 2, "STOP", "open_observation", 60, 60, .32,
                     919.68, ("LIQUIDATED", "STOP"), id="A32"),
        pytest.param((100,110,80,105), M, 65, {}, 2, "EXPIRED", "bar_close", 105, 105, .41,
                     1009.59, (), id="A36-expiry"),
        pytest.param((100,110,80,105), M, 65, {}, 2, "END", "bar_close", 105, 105, .41,
                     1009.59, (), id="A36-end"),
        pytest.param((60,90,58,85), M, 66, {"slippage": .01}, 2, "STOP", "open_observation", 60, 59.40,
                     .3208, 916.4792, (), id="A38"),
        pytest.param((110,120,90,100), (131,135,90,100), 135, {}, 2, "LIQUIDATED", "open_observation",
                     110, 110, 2.40, 977.60, (), id="A39"),
        pytest.param(N, D, 80, {"liquidation_fee": .001, "risk_per_trade": .04}, 2, "LIQUIDATED",
                     "intrabar_barrier", 80, 80, .36, 959.64, ("LIQUIDATED", "STOP"), id="T2-exact-adverse-tie"),
    ],
)
def test_exit_scenarios(trade_ohlc, mark_ohlc, stop, settings, exit_bar, reason, trigger,
                        reference, fill, fees, balance, contenders):
    count = 3 if reason == "END" and fill == 105 else 4
    trades = [candle(i, *(trade_ohlc if i == exit_bar else F)) for i in range(count)]
    marks = [candle(i, *(mark_ohlc if i == exit_bar else F)) for i in range(count)]
    order = intent(Direction.SHORT if stop > 100 else Direction.LONG, stop)
    if reason == "EXPIRED":
        order = replace(order, max_bars=2)
    result = replay({"A": trades}, {"A": marks}, {("A", 0): order}, **settings)
    (record,) = result.trades
    assert record.exit_reason == reason
    assert record.trigger_kind == trigger
    assert record.trigger_source == ("mark" if reason == "LIQUIDATED" else "trade")
    assert record.competing_exits == contenders
    assert record.execution_reference == pytest.approx(reference)
    assert record.exit_price == pytest.approx(fill)
    assert record.quantity == pytest.approx(2)
    assert record.fees == pytest.approx(fees)
    assert record.risk_amount == pytest.approx(2 * abs(record.entry_price - stop))
    assert record.r_multiple == pytest.approx((balance - 1000) / record.risk_amount)
    assert record.funding == 0
    assert result.equity_curve[-1][1] == pytest.approx(balance)
    if trigger == "open_observation":
        assert record.exit_boundary_ms == exit_bar * H
    if trigger == "intrabar_barrier":
        assert (record.exit_interval_start_ms, record.exit_interval_end_ms) == (exit_bar * H, (exit_bar + 1) * H)
    if reason == "END" and fill == 100:
        assert result.equity_curve[-2][1] == pytest.approx(999.80)


@pytest.mark.parametrize(
    ("trade_low", "reason", "price", "fees", "balance"),
    [
        pytest.param(69, "LIQUIDATED", 70, 1.60, 938.40, id="A25"),
        pytest.param(80, "END", 100, .40, 999.60, id="A31"),
    ],
)
def test_historical_trade_exit(trade_low, reason, price, fees, balance):
    config = BacktestConfig(initial_equity=1000, risk_per_trade=.07, leverage=3, maintenance_margin=1 / 30,
                            taker_fee=.001, liquidation_fee=.01, assumed_funding_8h=0, slippage=0)
    result = Backtester(config, Scripted({("A", 0): intent()})).run({
        "A": [candle(0), candle(1), candle(2, 100, 110, trade_low, 100), candle(3)]
    })
    (record,) = result.trades
    assert record.exit_reason == reason and record.liquidation_source == "trade"
    assert (record.exit_price, record.fees, result.equity_curve[-1][1]) == pytest.approx((price, fees, balance))
    assert result.mark_coverage == {}


def test_A35_open_beyond_stop_rejects_new_entry():
    result = replay({"A": [candle(0), candle(1, 60, 110, 55, 90)]},
                    {"A": [candle(0), candle(1, *GAP_MARK)]}, {("A", 0): intent()})
    assert result.trades == []
    assert result.equity_curve[-1][1] == 1000
    assert result.skipped == {"invalid_stop": 1}


def test_t10_mark_open_skips_quantity_below_minimum_notional():
    data = {"A": [candle(i) for i in range(3)]}
    result = replay(data, data, {("A", 0): intent()}, risk_per_trade=.0001)
    assert 1000 * .0001 / 35 * 100 < 5
    assert result.trades == [] and result.skipped == {"no_margin": 1}
    assert all(value == 1000 for _, value in result.equity_curve)


@pytest.mark.parametrize(("low", "rate", "reason", "balance"), [
    pytest.param(95, 0, "END", 998.20028, id="range-control"),
    pytest.param(89, 0, "STOP", 928.27028, id="range-only"),
    pytest.param(95, .01, "END", 991.20028, id="funding-only"),
    pytest.param(89, .01, "STOP", 921.27028, id="range-and-funding"),
])
def test_A37_independent_range_and_funding_perturbations(low, rate, reason, balance):
    trades = {"A": [candle(0), candle(1), candle(2, 100, 105, low, 100), candle(3)],
              "B": [candle(i) for i in range(4)]}
    marks = {symbol: [candle(i) for i in range(4)] for symbol in trades}
    result = replay(trades, marks, {("A", 0): intent(stop=90), ("B", H): intent()},
                    funding=FundingSchedule(0, stored={
                        "A": [Settlement(2 * H + 60_000, rate, RateSource.EXACT_SETTLEMENT, 100)],
                    }))
    a, b = sorted(result.trades, key=lambda trade: trade.symbol)
    assert a.exit_reason == reason and a.funding == pytest.approx(a.quantity * 100 * rate)
    assert b.entry_price == 100 and b.quantity == pytest.approx(1.99860)
    assert b.fees == pytest.approx(.39972) and result.equity_curve[-1][1] == pytest.approx(balance)


def test_A27_liquidation_cap_applies_to_raw_and_all_variations():
    funding = FundingSchedule(0, stored={"A": [Settlement(2 * H, .001, RateSource.EXACT_SETTLEMENT, 100)]})
    result = replay(
        {"A": [candle(0), candle(1), candle(2, 60, 100, 59, 100)]},
        {"A": [candle(0), candle(1), candle(2, *GAP_MARK)]},
        {("A", 0): intent(stop=55)}, funding=funding, risk_per_trade=.09,
    )
    (trade,) = result.trades
    assert trade.exit_reason == "LIQUIDATED" and trade.trigger_kind == "open_observation"
    assert (trade.funding, trade.fees, trade.proxy_price_pnl) == pytest.approx((.20, 1.40, -80))
    assert trade.gross_pnl == pytest.approx(-65.0666666667)
    assert (trade.net_pnl, trade.stress_price_only_net, trade.stress_cost_only_net,
            trade.stress_joint_net) == pytest.approx((-200 / 3,) * 4)
    assert result.equity_curve[-1][1] == pytest.approx(1000 - 200 / 3)


@pytest.mark.parametrize("simultaneous", [False, True], ids=["A28-carried", "A28-simultaneous"])
def test_intrabar_close_does_not_release_entry_slot(simultaneous):
    signal_b = 0 if simultaneous else H
    decision = signal_b // H + 1
    trade = {"A": [candle(i, *(N if i == decision else F)) for i in range(4)],
             "B": [candle(i) for i in range(4)]}
    marks = dict(trade, A=[candle(i, *(D if i == decision else F)) for i in range(4)])
    result = replay(trade, marks, {("A", 0): intent(priority=2), ("B", signal_b): intent()}, max_positions=1)
    assert [(t.symbol, t.exit_reason) for t in result.trades] == [("A", "LIQUIDATED")]
    assert result.skipped["max_positions"] == 1
    assert result.equity_curve[-1][1] == pytest.approx(958.20)


@pytest.mark.parametrize(
    ("side", "trade_ohlc", "mark_ohlc", "new", "funding", "closing", "exact", "estimated", "reason"),
    [
        pytest.param(Direction.LONG, (90,100,64,100), GAP_MARK, False, .182, 977.818, 4, 0,
                     "open_observation", id="A26"),
        pytest.param(Direction.LONG, N, D, False, .002, 958.198, 7, 1, "intrabar_barrier", id="A34-long"),
        pytest.param(Direction.SHORT, (100,120,90,100), (100,131,91,100), False, -.002, 957.402, 7, 1,
                     "intrabar_barrier", id="A34-short"),
        pytest.param(Direction.LONG, F, (69,105,68,100), True, 0, 997.80, 0, 0,
                     "open_observation", id="A40"),
    ],
)
def test_four_hour_funding_clock(side, trade_ohlc, mark_ohlc, new, funding, closing, exact, estimated, reason):
    t = 8 * H
    pulse = {t: (.001, 91), t + H: (-.002, 95), t + 2 * H: (.001, None)}
    settlements = []
    for i in range(17):
        rate, price = pulse.get(i * H, (0.0, 100.0))
        settlements.append(Settlement(i * H, rate, RateSource.EXACT_SETTLEMENT, price))
    trade = [replace(candle(i, *(trade_ohlc if i == 2 else F)), open_time_ms=i * 4 * H) for i in range(4)]
    marks = [MarkBar(i * 4 * H, *(mark_ohlc if i == 2 else F)) for i in range(4)]
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict",
                            initial_equity=1000, risk_per_trade=.07, maintenance_margin=1 / 30,
                            slippage=0, taker_fee=.001, liquidation_fee=.01)
    result = Backtester(config, Scripted({("A", 4 * H if new else 0): intent(side)}),
                        FundingSchedule(0, strict=True, stored={"A": settlements})).run(
        {"A": trade}, mark_history=MarkHistory("4h", 0, 16 * H, {"A": marks}),
    )
    (record,) = result.trades
    assert record.exit_reason == "LIQUIDATED" and record.trigger_kind == reason
    assert record.funding == pytest.approx(funding)
    assert result.funding_counts["EXACT_SETTLEMENT"] == exact + estimated
    assert result.funding_assumed == 0
    assert result.funding_price_counts["SETTLEMENT_MARK"] == exact
    assert result.funding_price_counts["ESTIMATED_BAR_CLOSE"] == estimated
    assert result.equity_curve[-1][1] == pytest.approx(closing)


def test_A47_multiple_carried_positions_and_ranked_entries():
    trade = {s: [candle(i, *((94,105,92,100) if i == 2 and s in "AC" else F)) for i in range(4)]
             for s in "ABCD"}
    marks = {s: [candle(i) for i in range(4)] for s in trade}
    orders = {("A", 0): intent(stop=90, priority=2), ("C", 0): intent(Direction.SHORT, 110),
              ("B", H): intent(priority=2), ("D", H): intent()}
    result = replay(trade, marks, orders)
    assert [t.exit_reason for t in result.trades] == ["END"] * 4
    records = {t.symbol: t for t in result.trades}
    assert (records["A"].quantity, records["C"].quantity, records["B"].quantity,
            records["D"].quantity) == pytest.approx((7, 6.99510, 1.91320098, 1.912818339804))
    assert result.equity_curve[-1][1] == pytest.approx(996.4357761360392)


@pytest.mark.parametrize(
    ("side", "stop", "stop_b", "trade_ohlc", "mark_ohlc", "funding", "risk", "qty_b", "balance"),
    [
        pytest.param(Direction.LONG, 90, 65, (94,105,92,100), F, 0, .07, 1.91460, 998.21708, id="A45"),
        pytest.param(Direction.LONG, 90, 65, (106,110,99,100), F, 0, .07, 1.99860, 998.20028, id="A46"),
        pytest.param(Direction.LONG, 65, 65, (90,100,64,100), GAP_MARK, .182, .07, 1.955636,
                     977.4268728, id="A48"),
        pytest.param(Direction.LONG, 55, 65, (60,100,59,100), GAP_MARK, .20, .09, 2.364685714286,
                     932.860396190476, id="A49"),
        pytest.param(Direction.LONG, 97, 99, (97.2,100,97.1,100), F, 0, .07, 4.5903, 994.4152733333, id="A50"),
        pytest.param(Direction.LONG, 65, 65, (121,125,64,100), D, 0, .07, 1.99960, 1039.28008, id="A52"),
        pytest.param(Direction.SHORT, 110, 65, (106,108,99,100), F, 0, .07, 1.91460, 998.21708, id="A53"),
    ],
)
def test_carried_equity_scenarios(side, stop, stop_b, trade_ohlc, mark_ohlc, funding, risk, qty_b, balance):
    trade = {"A": [candle(i, *(trade_ohlc if i == 2 else F)) for i in range(4)], "B": [candle(i) for i in range(4)]}
    marks = dict(trade, A=[candle(i, *(mark_ohlc if i == 2 else F)) for i in range(4)])
    schedule = FundingSchedule(0, stored={"A": [
        Settlement(2 * H, .001, RateSource.EXACT_SETTLEMENT, 91 if funding == .182 else 100),
    ]} if funding else {})
    result = replay(trade, marks, {("A", 0): intent(side, stop), ("B", H): intent(stop=stop_b)},
                    risk_per_trade=risk, funding=schedule)
    records = {t.symbol: t for t in result.trades}
    assert records["B"].quantity == pytest.approx(qty_b)
    assert records["A"].funding == pytest.approx(funding)
    assert result.equity_curve[-1][1] == pytest.approx(balance)


def test_A51_preflight_excludes_and_disappearance_fails_closed(monkeypatch):
    trade = {"A": [candle(i, *((94,105,92,100) if i == 2 else F)) for i in range(4)],
             "B": [candle(i) for i in range(4)]}
    marks = dict(trade, A=[candle(i) for i in (0, 1, 3)])
    orders = {("A", 0): intent(stop=90), ("B", H): intent()}
    result = replay(trade, marks, orders)
    assert result.replayed_symbols == ["B"] and "missing_internal" in result.mark_excluded["A"]
    assert result.mark_coverage["A"]["missing_intervals"] == [(2 * H, 3 * H)]
    (record,) = result.trades
    assert record.quantity == pytest.approx(2)
    assert result.equity_curve[-1][1] == pytest.approx(999.60)

    original = _QualifiedMarks.at

    def disappear(self, symbol, time_ms, bar_ms):
        if symbol == "A" and time_ms == 2 * H:
            raise MarkHistoryError("mark_input_integrity_error", "fixture removed admitted opening")
        return original(self, symbol, time_ms, bar_ms)

    monkeypatch.setattr(_QualifiedMarks, "at", disappear)
    with pytest.raises(MarkHistoryError, match="fixture removed admitted opening") as caught:
        replay(trade, trade, orders)
    assert caught.value.reason == "mark_input_integrity_error"


@pytest.mark.parametrize(
    ("trade_open", "rate", "raw_price", "raw_net", "stress", "price_flags", "net_flags"),
    [
        pytest.param(100, -.015, 0, .80, (-60.58, -.20, -61.27), 0, 1, id="A42-net-only"),
        pytest.param(102, .015, 4, -1.24, (-66.58, -2.26, -200 / 3), 1, 0, id="A43-price-only"),
    ],
)
def test_single_liquidation_profit_condition_blocks(trade_open, rate, raw_price, raw_net, stress, price_flags, net_flags):
    result = replay(
        {"A": [candle(0), candle(1), candle(2, trade_open, 110, 80, 100)]},
        {"A": [candle(0), candle(1), candle(2, *GAP_MARK)]}, {("A", 0): intent()},
        funding=FundingSchedule(0, stored={"A": [Settlement(2 * H, rate, RateSource.EXACT_SETTLEMENT, 100)]}),
    )
    (record,) = result.trades
    assert result.funding_actual == 1 and record.funding == pytest.approx(200 * rate)
    assert (record.proxy_price_pnl, record.net_pnl) == pytest.approx((raw_price, raw_net))
    assert (record.stress_price_only_net, record.stress_cost_only_net, record.stress_joint_net) == pytest.approx(stress)
    assert result.equity_curve[-1][1] == pytest.approx(1000 + raw_net)
    diagnostics = liquidation_diagnostics(result)
    assert (diagnostics["positive_proxy_price_count"], diagnostics["positive_raw_net_count"]) == (price_flags, net_flags)
    assert diagnostics["positive_proxy_price_pnl"] == pytest.approx(max(0, raw_price))
    assert diagnostics["positive_raw_net_pnl"] == pytest.approx(max(0, raw_net))
    assert diagnostics["research_screen"]["status"] == "blocked_unverified_liquidation_profit"
    assert set(diagnostics["research_screen"]["reasons"]) - {"engineering_only", "exploratory_funding_policy"} == {
        "blocked_unverified_liquidation_profit",
    }


def test_A44_zero_liquidation_rate_has_no_cost_uplift():
    result = replay({"A": [candle(0), candle(1), candle(2, *N)]},
                    {"A": [candle(0), candle(1), candle(2, *D)]},
                    {("A", 0): intent()}, liquidation_fee=0)
    (record,) = result.trades
    assert record.exit_reason == "LIQUIDATED"
    assert (record.fees, record.net_pnl, record.stress_price_only_net, record.stress_cost_only_net,
            record.stress_joint_net) == pytest.approx((.20, -40.20, -60.20, -40.20, -60.20))
    assert result.equity_curve[-1][1] == pytest.approx(959.80)
    diagnostics = liquidation_diagnostics(result)
    assert diagnostics["positive_proxy_price_count"] == diagnostics["positive_raw_net_count"] == 0
    assert diagnostics["sensitivity_net_deltas"]["cost_only"] == 0
    assert set(diagnostics["research_screen"]["reasons"]) == {"engineering_only", "exploratory_funding_policy"}


@pytest.mark.parametrize("missing", [None, float("nan")], ids=["missing", "nonfinite"])
def test_missing_sensitivity_is_an_independent_block(missing):
    result = replay({"A": [candle(0), candle(1), candle(2, *N)]},
                    {"A": [candle(0), candle(1), candle(2, *D)]}, {("A", 0): intent()})
    (record,) = result.trades
    control = liquidation_diagnostics(result)["research_screen"]
    assert set(control["reasons"]) == {"engineering_only", "exploratory_funding_policy"}
    result.trades[0] = replace(record, stress_joint_net=missing)
    screen = liquidation_diagnostics(result)["research_screen"]
    assert screen["status"] == "blocked"
    assert set(screen["reasons"]) - set(control["reasons"]) == {"liquidation_sensitivity_unavailable"}


def test_nonconservative_sensitivity_is_an_independent_block():
    # The unusually large liquidation fee falls with the stressed trade price.
    # Its reduction can exceed the additional price loss. Funding stays fixed.
    result = replay({"A": [candle(0), candle(1), candle(2, *N)]},
                    {"A": [candle(0), candle(1), candle(2, *D)]}, {("A", 0): intent()},
                    funding=FundingSchedule(0, stored={
                        "A": [Settlement(2 * H, -1.05, RateSource.EXACT_SETTLEMENT, 100)],
                    }), liquidation_fee=1.1)
    (record,) = result.trades
    assert record.proxy_price_pnl == -40
    assert record.funding == -210
    assert record.net_pnl == pytest.approx(-6.2)
    assert record.stress_price_only_net == pytest.approx(-4.2)
    assert record.stress_cost_only_net < record.net_pnl
    assert record.stress_joint_net < record.net_pnl
    screen = liquidation_diagnostics(result)["research_screen"]
    assert screen["status"] == "blocked"
    assert set(screen["reasons"]) - {"engineering_only", "exploratory_funding_policy"} == {
        "liquidation_sensitivity_nonconservative",
    }
