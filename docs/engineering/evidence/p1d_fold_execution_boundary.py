"""Check release-side price validation, gap handling and independent fold balances."""

from __future__ import annotations

import json
from dataclasses import replace

from backtest.engine import Backtester
from backtest.funding import FundingSchedule
from backtest.models import BacktestConfig, BacktestResult
from research.contracts import BAR_MS, ResearchError, Span
from research.replay import ExecutionProjection, ReleaseBridge, run_fold_arm
from shared.models import Direction
from strategy.base import Bar, BarContinuityError, TradeIntent

W = BAR_MS


def main() -> None:
    begin = Span(start=0, end=3 * W)
    bars = [Bar(0, 100, 100, 100, 100, 10), Bar(W, 100, 102, 99, 101, 10),
            Bar(2 * W, 101, 104, 101, 103, 10)]
    intent = TradeIntent(Direction.LONG, 95., 110., 4)
    orders = ((W, "A", intent),)
    cfg = BacktestConfig(timeframe="4h", initial_equity=1000, risk_per_trade=.01, leverage=2,
                         maker_fee=0., taker_fee=0., slippage=0., assumed_funding_8h=0.)

    def run(items: list[Bar], config: BacktestConfig = cfg) -> BacktestResult:
        projection = ExecutionProjection({"A": items}, {}, FundingSchedule(0.), begin)
        return run_fold_arm(config, projection, orders, name="w10-local")

    clean = run(bars)
    filled, = clean.trades
    assert filled.entry_time_ms == W and filled.exit_time_ms == 3 * W
    assert filled.entry_price == 100. and filled.exit_price == 103.
    assert filled.quantity == 2. and filled.net_pnl == 6.
    assert filled.exit_reason == "END" and clean.equity_curve[-1] == (3 * W, 1006.)

    repairs = {
        "release_close_above_target": ([replace(bars[0], high=121., close=120.), *bars[1:]], cfg),
        "next_open_below_stop": ([bars[0], replace(bars[1], open=94., low=93.), bars[2]], cfg),
        "slipped_entry_above_target": (
            [bars[0], replace(bars[1], open=109., high=109.), bars[2]], replace(cfg, slippage=.02),
        ),
    }
    reasons = {}
    for name, (data, config) in repairs.items():
        assert ReleaseBridge(orders, begin).on_bar("A", data[0]) == intent
        replay = run(data, config)
        assert not replay.trades and replay.equity_curve[-1] == (3 * W, 1000.)
        assert sum(replay.skipped.values()) == 1
        reasons[name] = replay.skipped
    assert reasons["release_close_above_target"] == {"invalid_target": 1}
    assert reasons["next_open_below_stop"] == {"invalid_stop": 1}
    assert reasons["slipped_entry_above_target"] == {"invalid_target": 1}

    gapped = [bars[0], bars[2]]
    try:
        Backtester(cfg, ReleaseBridge(orders, begin), FundingSchedule(0.)).run({"A": gapped}, trade_from_ms=0)
    except BarContinuityError:
        pass
    else:
        raise AssertionError("The shared engine accepted noncontiguous input")
    pending_release = ReleaseBridge(orders, begin)
    assert pending_release.on_bar("B", bars[0]) is None
    assert pending_release.on_bar("A", bars[1]) is None
    try:
        run(gapped)
    except ResearchError as error:
        assert error.reason == "execution_coverage"
    else:
        raise AssertionError("A fold accepted an execution gap")

    end = Span(start=3 * W, end=6 * W)
    follow = [replace(row, open_time_ms=row.open_time_ms + 3 * W) for row in bars]
    empty = run_fold_arm(cfg, ExecutionProjection({"A": follow}, {}, FundingSchedule(0.), end),
                         ((3 * W, "A", intent), (6 * W, "A", intent)), name="w10-local-next")
    assert not empty.trades and empty.signals == 0
    assert empty.equity_curve == [(index * W, 1000.) for index in range(3, 7)]
    print(json.dumps({"terminal_equity": 1006., "leading_entry_ms": W, "trailing_exit_ms": 3 * W,
                      "denials": reasons, "engine_gap": "BarContinuityError", "missed_intent_release": "discarded", "next_fold": empty.equity_curve},
                     sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
