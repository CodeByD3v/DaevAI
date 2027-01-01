"""Independent fixed-quantity funding, fee and equity reconciliation."""

from dataclasses import replace
from decimal import Decimal

import pytest

from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.models import BacktestConfig
from research.contracts import BAR_MS, ResearchError, Span
from research.funding_sensitivity import (
    adjudicate_price_sensitivity,
    reprice_fixed_path,
)
from research.replay import ExecutionProjection, run_fold_arm, stress_costs
from research.robustness import BootstrapSpec, PairedFold
from shared.models import Direction
from strategy.base import Bar, TradeIntent

W = BAR_MS
D = Decimal


@pytest.mark.parametrize("factor", (1., 1.5))
def test_fixed_path_estimated_and_reported_funding_reconcile_at_base_and_stress(factor: float) -> None:
    config = stress_costs(BacktestConfig(
        timeframe="4h", initial_equity=1_000, liquidation_source="mark", funding_mode="strict",
        risk_per_trade=.02, taker_fee=.002, slippage=.001,
    ), factor)
    values = (100., 111., 108., 107., 104.)
    trade = [Bar(i * W, 100, max(100, price) + 1, 99, price, 10) for i, price in enumerate(values)]
    marks = [MarkBar(i * W, 100, max(100, price) + 1, 99, price)
             for i, price in enumerate((100., 109., 105., 106., 104.))]
    stored = [
        Settlement(0, 0., RateSource.EXACT_SETTLEMENT, 100.),
        Settlement(2 * W, .01, RateSource.EXACT_SETTLEMENT),
        Settlement(4 * W, -.005, RateSource.EXACT_SETTLEMENT, 105.),
        Settlement(6 * W, 0., RateSource.EXACT_SETTLEMENT, 100.),
    ]
    execution = ExecutionProjection({"A": trade}, {"A": marks}, FundingSchedule(0, stored={"A": stored}, strict=True),
                                    Span(start=0, end=5 * W))
    arm = run_fold_arm(config, execution, ((W, "A", TradeIntent(Direction.LONG, 90., 150., 9)),), name="fixture")
    booked, = arm.trades
    support = reprice_fixed_path(execution, arm)
    assert support == reprice_fixed_path(execution, arm)
    assert booked.exit_reason == "END" and booked.entry_time_ms == W
    quantity = D(str(booked.quantity))
    raw = quantity * (D(str(booked.exit_price)) - D(str(booked.entry_price)))
    costs = D(str(config.taker_fee)) * quantity * (D(str(booked.entry_price)) + D(str(booked.exit_price)))
    baseline = quantity * (D(".01") * D("111") - D(".005") * D("105"))
    alternative = quantity * (D(".01") * D("109") - D(".005") * D("105"))
    assert (support.exact_prices, support.estimated_prices) == (1, 1)
    assert support.fees == pytest.approx(float(costs), abs=1e-10)
    assert support.booked_funding == pytest.approx(float(baseline), abs=1e-10)
    assert support.alternative_funding == pytest.approx(float(alternative), abs=1e-10)
    assert support.booked_net == pytest.approx(float(raw - costs - baseline), abs=1e-10)
    assert support.alternative_net == pytest.approx(float(raw - costs - alternative), abs=1e-10)
    assert support.equity[-1] == pytest.approx((5 * W, float(D(1000) + raw - costs - alternative)), abs=1e-10)
    assert support.equity[1] == arm.equity_curve[1]
    assert support.equity[2][1] - arm.equity_curve[2][1] == pytest.approx(float(baseline - alternative))
    with pytest.raises(ResearchError, match="funding_price_input_unavailable"):
        reprice_fixed_path(replace(execution, marks={"A": marks[2:]}), arm)
    missing = FundingSchedule(0, stored={"A": stored[2:]}, strict=True)
    with pytest.raises(ResearchError, match="funding_price_reconciliation"):
        reprice_fixed_path(replace(execution, funding=missing), arm)


def test_alternative_price_inference_retains_economic_veto_despite_statistical_significance() -> None:
    family = ("cash-base", "ema-base", "take-all-base", "cash-stress", "ema-stress", "take-all-stress")
    spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=999,
                         alpha=.05, seed=197, plausibility_sha256="a" * 64)
    # Binary values keep the hand-selected margins independent of float rounding.
    strong, weak = 4 / 4096, 1 / 4096
    original = tuple(PairedFold(f"fold-{idx}", idx * 72 * W, family, ((strong,) * 6,) * 64)
                     for idx in range(3))
    adverse = tuple(replace(fold, rows=((strong, strong, strong, weak, strong, strong),) * 64)
                    for fold in original)
    accepted, blockers = adjudicate_price_sensitivity(original, spec, 2 / 4096)
    assert not blockers
    result, blockers = adjudicate_price_sensitivity(adverse, spec, 2 / 4096)
    assert blockers == ("cash-stress",)
    assert result.lengths[0].comparisons[3].adjusted_p == .006
    assert tuple(row.index_sha256 for row in result.lengths) == tuple(row.index_sha256 for row in accepted.lengths)
