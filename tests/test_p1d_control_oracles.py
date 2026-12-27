"""Finite synthetic financial truth checks, without Monte Carlo calibration claims."""

from dataclasses import replace

import pytest

from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.models import BacktestConfig
from research.contracts import BAR_MS, Span
from research.controls import block_permute, random_entries
from research.replay import ExecutionProjection, cash_equity, run_fold_arm, stress_costs
from research.reports import GateEvidence, QualificationCheck, qualify
from research.robustness import BootstrapSpec, PairedFold, aligned_differences, infer
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from strategy.ema_cross import EmaCrossStrategy

W = BAR_MS
PERIODS = 24
FAMILY = tuple(f"{arm}-{cost}" for cost in ("base", "stress") for arm in ("cash", "ema", "take-all"))


def fixture(*, edge: bool) -> tuple[BacktestConfig, ExecutionProjection]:
    candles = [
        Bar(index * W, 100, 105 if edge and index % 4 == 1 else 100,
            94 if edge and index % 4 == 3 else 100, 100, 1)
        for index in range(PERIODS)
    ]
    marks = [MarkBar(bar.open_time_ms, bar.open, bar.high, bar.low, bar.close) for bar in candles]
    funding = FundingSchedule(0, stored={"A": [
        Settlement(offset * W, 0, RateSource.EXACT_SETTLEMENT, 100) for offset in range(0, PERIODS + 1, 2)
    ]}, strict=True)
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict",
                            initial_equity=10000, leverage=1, risk_per_trade=.01,
                            maker_fee=.001, taker_fee=.001, slippage=.001)
    return config, ExecutionProjection({"A": candles}, {"A": marks}, funding, Span(start=0, end=PERIODS * W))


def test_flat_settled_market_establishes_complete_null_for_both_costs() -> None:
    config, execution = fixture(edge=False)
    orders = tuple((i * W, "A", TradeIntent(Direction.LONG, 95, 104, 1)) for i in range(1, PERIODS, 2))
    reference = EmaCrossStrategy()
    assert all(reference.on_bar("A", bar) is None for bar in execution.trade["A"])
    for factor in (1.0, 1.5):
        active = stress_costs(config, factor)
        candidate = run_fold_arm(active, execution, orders, name="candidate")
        take_all = run_fold_arm(active, execution, orders, name="take-all")
        ema = run_fold_arm(active, execution, (), name="ema")
        cash = cash_equity(config.initial_equity, execution.window)
        assert tuple(ema.equity_curve) == cash
        assert candidate.trades and candidate.trades == take_all.trades
        assert all(trade.funding == 0 and trade.net_pnl < 0 for trade in candidate.trades)
        assert all(value <= 0 for value in aligned_differences(execution.window, candidate.equity_curve, cash))
        assert aligned_differences(execution.window, candidate.equity_curve, take_all.equity_curve) == (0,) * PERIODS


@pytest.mark.parametrize("target,expected_status", ((104, "PASS"), (100.325, "FAIL")))
def test_known_edge_uses_both_cost_arms_and_an_independent_cash_oracle(target: float, expected_status: str) -> None:
    config, execution = fixture(edge=True)
    all_orders = tuple((i * W, "A", TradeIntent(Direction.LONG, 95, target, 2)) for i in range(1, PERIODS, 2))
    winner_orders = all_orders[::2]
    changes: list[tuple[float, ...]] = []
    for factor in (1.0, 1.5):
        active = stress_costs(config, factor)
        candidate = run_fold_arm(active, execution, winner_orders, name="candidate")
        take_all = run_fold_arm(active, execution, all_orders, name="take-all")
        ema = run_fold_arm(active, execution, (), name="ema")
        cash = cash_equity(config.initial_equity, execution.window)
        assert len(candidate.trades) == 6 and len(take_all.trades) == 12
        assert tuple(ema.equity_curve) == cash
        # The known winning and losing candles hit only their own threshold.
        for result, modes in ((candidate, (True,) * 6), (take_all, (True, False) * 6)):
            equity = config.initial_equity
            for trade, won in zip(result.trades, modes, strict=True):
                entry = 100 * (1 + .001 * factor)
                exit_price = target if won else 95 * (1 - .001 * factor)
                quantity = (equity * .01) / (entry - 95)
                expected = quantity * (exit_price - entry - (entry + exit_price) * .001 * factor)
                assert trade.quantity == pytest.approx(quantity)
                assert trade.net_pnl == pytest.approx(expected)
                equity += expected
            assert result.equity_curve[-1][1] == pytest.approx(equity)
        changes.extend(aligned_differences(execution.window, candidate.equity_curve, control)
                       for control in (cash, ema.equity_curve, take_all.equity_curve))
    grid = tuple(zip(*changes, strict=True))
    folds = tuple(PairedFold(f"fixture-{index}", index * PERIODS * W, FAMILY, grid) for index in range(3))
    bootstrap = BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999, alpha=.05,
                              seed=514, plausibility_sha256="a" * 64)
    statistics = infer(folds, bootstrap)
    comparisons = tuple(QualificationCheck(item.hypothesis_id, item.estimate, item.adjusted_p,
                                           item.lower, item.upper, .00001, .000005)
                        for item in statistics.lengths[0].comparisons)
    # This tests the decision rule under hypothetical qualification. Synthetic evidence stays recorded.
    evidence = GateEvidence(False, True, "a" * 64, True, True, True)
    assert qualify(evidence, comparisons[:3], FAMILY[:3], alpha=.05).status == "PASS"
    assert qualify(evidence, comparisons, FAMILY, alpha=.05).status == expected_status
    assert qualify(replace(evidence, synthetic=True), comparisons, FAMILY, alpha=.05).status == "RECORDED"
    assert qualify(replace(evidence, risk_veto=True), comparisons, FAMILY, alpha=.05).status == "FAIL"


def test_placebo_mechanics_preserve_frequency_masks_cohorts_and_tail() -> None:
    cohorts = {"first": tuple(range(7)), "second": tuple(range(8, 13))}
    actual = random_entries(cohorts, {"first": 3, "second": 2}, seed=42)
    assert actual == random_entries(cohorts, {"second": 2, "first": 3}, seed=42)
    assert len(set(actual)) == 5
    assert [sum(value in cohort for value in actual) for cohort in cohorts.values()] == [3, 2]
    rows = ((1, None), (2, 20), (3, 30), (4, 40), (5, None), (6, 60), (7, 70))
    shuffled = block_permute(rows, 2, 42)
    assert shuffled[-1] == rows[-1]
    assert shuffled[2:4] == rows[2:4]
    assert {shuffled[:2], shuffled[4:6]} == {rows[:2], rows[4:6]}
    assert [tuple(x is None for x in row) for row in shuffled] == [
        tuple(x is None for x in row) for row in rows
    ]
