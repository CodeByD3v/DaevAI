"""Frozen financial and behavioral projection at audited main 29dcc2c."""

import hashlib
import json
from dataclasses import asdict, fields

import pytest

from backtest.engine import Backtester
from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar, MarkHistory
from backtest.models import BacktestConfig
from docs.engineering.evidence.p1a_differential_probe import HOUR, random_cases
from shared.models import Direction
from strategy.base import Bar, TradeIntent

SEED = 202612191
GOLDEN = {
    "trade": (6328, "40e58c73511034c36edaef0aae344310f56e6974fb0e1f901b4961d023b79d50"),
    "mark": (6328, "cbfe507a3727e0fdcc966bd7de03181616cf730b7ad3517ee2683401e97aff12"),
}


def projection(source, **run_options):
    digest = hashlib.sha256()
    decisions = []
    trade_count = 0

    class Scripted:
        name = "p1b parity fixture"

        def __init__(self, orders):
            self.orders = orders

        def on_bar(self, symbol, bar):
            order = self.orders.get((symbol, bar.open_time_ms))
            decisions.append((symbol, bar.open_time_ms, repr(order)))
            return order

    for raw_bars, raw_orders, raw_rates, options in random_cases(SEED):
        bars = {s: [Bar(*row) for row in rows] for s, rows in raw_bars.items()}
        orders = {
            key: TradeIntent(Direction[side], stop, target, expiry, confidence=rank)
            for key, (side, stop, target, expiry, rank) in raw_orders.items()
        }
        funding = FundingSchedule(0, stored={
            s: [Settlement(t, rate, RateSource.EXACT_SETTLEMENT, price) for t, rate, price in rates]
            for s, rates in raw_rates.items()
        })
        config = BacktestConfig(**({
            "initial_equity": 1000, "maintenance_margin": 1 / 30, "taker_fee": .001,
            "liquidation_fee": .01, "assumed_funding_8h": 0, "liquidation_source": source,
        } | options))
        history = None
        if source == "mark":
            marks = {s: [MarkBar(*row[:5]) for row in rows] for s, rows in raw_bars.items()}
            end = max(series[-1].open_time_ms for series in bars.values()) + HOUR
            history = MarkHistory("1h", 0, end, marks)
        decisions.clear()
        result = Backtester(config, Scripted(orders), funding).run(bars, mark_history=history, **run_options)
        if run_options.get("capture_diagnostics") and not result.insufficient_data:
            assert result.diagnostics is not None
            assert result.diagnostics.status in ("complete", "partial"), result.diagnostics.reasons
        trade_count += len(result.trades)
        original = {field.name: getattr(result, field.name) for field in fields(result)
                    if field.name != "diagnostics"}
        original["config"] = asdict(result.config)
        original["trades"] = [asdict(trade) for trade in result.trades]
        digest.update(json.dumps([original, decisions], sort_keys=True, allow_nan=False).encode())
    return trade_count, digest.hexdigest()


if __name__ == "__main__":
    for source in ("trade", "mark"):
        print(source, *projection(source))


@pytest.mark.parametrize("source", ["trade", "mark"])
@pytest.mark.parametrize("capture", [False, True])
def test_p1b_frozen_main_projection(source, capture):
    assert projection(source, capture_diagnostics=capture) == GOLDEN[source]
