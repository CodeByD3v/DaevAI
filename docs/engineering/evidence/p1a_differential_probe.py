"""Compare the immutable pre-merge and merged P1-A engines on synthetic data."""

from __future__ import annotations

import argparse
import io
import json
import math
import platform
import random
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

OLD = "f462266db661851a5a09f8001f3b34629b57e9ee"
NEW = "7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550"
TRADE_SEED = 202612181
EQUAL_MARK_SEED = 202612182
CASES = 400
HOUR = 3_600_000
LEGACY_FIELDS = (
    "symbol", "direction", "entry_time_ms", "exit_time_ms", "entry_price", "exit_price", "quantity",
    "gross_pnl", "fees", "funding", "net_pnl", "risk_amount", "r_multiple", "bars_held", "exit_reason", "rationale",
)


def random_cases(seed: int):
    rng = random.Random(seed)
    for _ in range(CASES):
        bars, orders, funding = {}, {}, {}
        length = rng.randint(12, 26)
        for symbol in ("A", "B", "C")[:rng.randint(2, 3)]:
            series, settlements = [], []
            previous_close = 100.0
            for i in range(length):
                open_ = round(previous_close * rng.choice((.80, .95, 1.0, 1.0, 1.05, 1.20)), 6)
                close = round(open_ * rng.uniform(.89, 1.11), 6)
                high = round(max(open_, close) * rng.uniform(1.0, 1.35), 6)
                low = round(min(open_, close) * rng.uniform(.65, 1.0), 6)
                series.append((i * HOUR, open_, high, low, close, 1000.0))
                if rng.random() < .55:
                    side = rng.choice(("LONG", "SHORT"))
                    sign = 1 if side == "LONG" else -1
                    orders[symbol, i * HOUR] = (
                        side, close * (1 - sign * rng.choice((.12, .24, .38))),
                        close * (1 + sign * rng.choice((.14, .26, .38))), rng.randint(2, 5), rng.randint(1, 3),
                    )
                if i % 4 == 2:
                    settlements.append((i * HOUR, rng.choice((-.001, 0.0, .001)), close))
                previous_close = close
            bars[symbol] = series
            funding[symbol] = settlements
        options = {
            "risk_per_trade": rng.choice((.025, .045, .07)),
            "leverage": rng.choice((2.0, 3.0, 4.0)), "max_positions": rng.choice((1, 2, 3)),
            "slippage": rng.choice((0.0, .001)),
        }
        yield bars, orders, funding, options


def examples():
    flat = (100, 100, 100, 100)

    def bars(*rows):
        return [(i * HOUR, *row, 1000) for i, row in enumerate(rows)]

    same_price = {"A": bars(flat, flat, (100, 110, 69, 100), flat)}
    sizing = {
        "A": bars(flat, flat, (100, 105, 89, 100), flat),
        "B": bars(flat, flat, flat, (100, 121, 100, 120)),
    }
    return {
        "different_fill_reference": (same_price, {("A", 0): ("LONG", 65, 120, 10, 1)}, {}, {}),
        "simultaneous_stop_and_liquidation": (
            same_price, {("A", 0): ("LONG", 85, 120, 10, 1)}, {}, {"risk_per_trade": .03},
        ),
        "causal_opening_size": (
            sizing, {("A", 0): ("LONG", 90, 120, 10, 1), ("B", HOUR): ("LONG", 65, 120, 10, 1)}, {}, {},
        ),
    }


def worker(mode: str, seed: int) -> dict:
    sys.path.insert(0, str(Path.cwd()))
    from backtest.engine import Backtester
    from backtest.funding import FundingSchedule, RateSource, Settlement
    from backtest.models import BacktestConfig
    from shared.models import Direction
    from strategy.base import Bar, TradeIntent

    class Scripted:
        name = "synthetic differential fixture"

        def __init__(self, orders):
            self.orders = orders

        def on_bar(self, symbol, bar):
            return self.orders.get((symbol, bar.open_time_ms))

    def replay(case):
        raw_bars, raw_orders, raw_funding, options = case
        bars = {sym: [Bar(*row) for row in series] for sym, series in raw_bars.items()}
        orders = {
            key: TradeIntent(Direction[side], stop, target, max_bars, confidence=priority)
            for key, (side, stop, target, max_bars, priority) in raw_orders.items()
        }
        funding = FundingSchedule(0, stored={
            sym: [Settlement(t, rate, RateSource.EXACT_SETTLEMENT, price) for t, rate, price in series]
            for sym, series in raw_funding.items()
        })
        settings = {
            "initial_equity": 1000.0, "risk_per_trade": .07, "leverage": 3.0,
            "maintenance_margin": 1 / 30, "taker_fee": .001, "maker_fee": .0005,
            "liquidation_fee": .01, "assumed_funding_8h": 0.0, "slippage": 0.0,
        } | options
        if mode == "mark":
            from backtest.mark import MarkBar, MarkHistory

            marks = {sym: [MarkBar(*row[:5]) for row in series] for sym, series in raw_bars.items()}
            end = max(series[-1][0] for series in raw_bars.values()) + HOUR
            engine = Backtester(BacktestConfig(**settings, liquidation_source="mark"), Scripted(orders), funding)
            result = engine.run(bars, mark_history=MarkHistory("1h", 0, end, marks))
        else:
            engine = Backtester(BacktestConfig(**settings), Scripted(orders), funding)
            result = engine.run(bars)
        assert not result.insufficient_data
        return {
            "trades": [{name: getattr(trade, name) for name in LEGACY_FIELDS} for trade in result.trades],
            "equity": result.equity_curve,
        }

    return {"cases": [replay(case) for case in random_cases(seed)],
            "examples": {name: replay(case) for name, case in examples().items()}}


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def archive(repo: Path, checkout: Path, revision: str) -> None:
    files = git(repo, "archive", "--format=zip", revision, "--", "backtest", "core", "risk", "shared", "strategy", "storage")
    with ZipFile(io.BytesIO(files)) as source:
        source.extractall(checkout)


def run_worker(checkout: Path, mode: str, seed: int) -> dict:
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", mode, "--seed", str(seed)]
    return json.loads(subprocess.check_output(command, cwd=checkout))


def equity(case: dict) -> float:
    return case["equity"][-1][1]


def count_differences(pairs: list[tuple[dict, dict]]) -> dict:
    differences = [equity(mark) - equity(trade) for trade, mark in pairs if trade != mark]
    return {
        "scenarios": len(pairs), "exact_matches": len(pairs) - len(differences), "different": len(differences),
        "higher_final_equity": sum(delta > 1e-9 for delta in differences),
        "lower_final_equity": sum(delta < -1e-9 for delta in differences),
        "same_final_equity_within_1e_9": sum(abs(delta) <= 1e-9 for delta in differences),
    }


def compare(repo: Path) -> dict:
    with TemporaryDirectory(prefix="p1a-differential-") as folder:
        old, new = Path(folder) / "old", Path(folder) / "new"
        archive(repo, old, OLD)
        archive(repo, new, NEW)
        legacy = run_worker(old, "trade", TRADE_SEED)
        merged = run_worker(new, "trade", TRADE_SEED)
        same_trade = run_worker(new, "trade", EQUAL_MARK_SEED)
        same_mark = run_worker(new, "mark", EQUAL_MARK_SEED)

    assert legacy == merged, "historical trade records or equity paths changed"
    example_pairs = {
        name: {"trade": merged["examples"][name], "equal_marks": mark}
        for name, mark in same_mark["examples"].items()
    }
    expected = {
        "different_fill_reference": (("LIQUIDATED", 70, 938.40), ("LIQUIDATED", 69, 936.42)),
        "simultaneous_stop_and_liquidation": (("STOP", 85, 969.63), ("LIQUIDATED", 69, 936.42)),
    }
    for name, values in expected.items():
        for result, (reason, price, final_equity) in zip(example_pairs[name].values(), values, strict=True):
            assert result["trades"][0]["exit_reason"] == reason
            assert math.isclose(result["trades"][0]["exit_price"], price)
            assert math.isclose(equity(result), final_equity)
    sizes = example_pairs["causal_opening_size"]
    for result, expected_quantity in zip(sizes.values(), (1.85734, 1.99860), strict=True):
        quantity = next(trade["quantity"] for trade in result["trades"] if trade["symbol"] == "B")
        assert math.isclose(quantity, expected_quantity)
    assert equity(sizes["equal_marks"]) > equity(sizes["trade"])
    trades = [trade for case in merged["cases"] for trade in case["trades"]]
    return {
        "old_revision": OLD, "new_revision": NEW,
        "engine_blobs": {ref: git(repo, "rev-parse", f"{ref}:backtest/engine.py").decode().strip()
                         for ref in (OLD, NEW)},
        "python": platform.python_version(), "platform": platform.platform(),
        "trade_compatibility": {
            "seed": TRADE_SEED, "scenarios": len(merged["cases"]), "trades": len(trades),
            "liquidations": sum(trade["exit_reason"] == "LIQUIDATED" for trade in trades),
            "exact_projected_trade_and_equity_matches": len(merged["cases"]),
        },
        "equal_mark_and_trade": {
            "seed": EQUAL_MARK_SEED,
            **count_differences(list(zip(same_trade["cases"], same_mark["cases"], strict=True))),
        },
        "examples": example_pairs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--worker", choices=("trade", "mark"), help=argparse.SUPPRESS)
    parser.add_argument("--seed", type=int, help=argparse.SUPPRESS)
    options = parser.parse_args()
    print(json.dumps(worker(options.worker, options.seed) if options.worker else compare(options.repo),
                     indent=2, allow_nan=False))
