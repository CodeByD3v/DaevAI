"""Independent exact-rational EMA and ATR recurrences over the registered synthetic fixture."""

from __future__ import annotations

import asyncio
import importlib
import json
import math
import sys
from collections import Counter
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

W = 14_400_000
MARKETS = ("AAA", "BBB")
GAP_OPEN = 95
WARMUP = 35


def common_key(row):
    return row["symbol"], row["cutoff_ms"], row["release_ms"], row["close_price"]


def analytic_direction(weights, close, precise_previous):
    fast, slow = weights
    previous_difference = fast - slow
    alpha_fast, alpha_slow = F(2, 13), F(2, 27)
    updated = (fast * (1 - alpha_fast) + alpha_fast * close,
               slow * (1 - alpha_slow) + alpha_slow * close)
    difference = updated[0] - updated[1]
    sign = int(previous_difference <= 0 < difference) - int(previous_difference >= 0 > difference)
    true_range = max(close + F(3, 2), precise_previous) - min(close - 1, precise_previous)
    return updated, sign, true_range


def independent_record(report, fold, lag, metrics):
    pairs = tuple(map(common_key, report["ema"]))
    assert pairs == tuple(map(common_key, report["cohort"]))
    end = fold.validation.end // W
    first_end = fold.validation.start // W - WARMUP + 1
    assert [(cutoff, market) for market, cutoff, _, _ in pairs] == [
        (close * W + lag, market) for close in range(first_end, end) for market in MARKETS
    ]
    state = {}
    observed_gap = []
    bbb_emissions = []
    for row in report["ema"]:
        market, cutoff, release, actual = common_key(row)
        closed, residual = divmod(cutoff, W)
        opened = closed - 1
        assert residual == lag
        assert release == (closed + bool(lag)) * W
        if market == "BBB" and opened == GAP_OPEN:
            assert actual is None and row["reason"] == "decision_candle_unavailable" and row["intent"] is None
            assert state.pop(market)[0] > 26
            observed_gap.append(cutoff)
            continue
        price = F(100) + F((opened + 3 * MARKETS.index(market)) % 17, 5)
        assert actual == float(price)
        count, weights, previous, atr = state.get(market, (0, (price, price), price, F(0)))
        weights, cross, tr = analytic_direction(weights, price, previous)
        if count:
            # Start with the mean of the first 14 true ranges, then Wilder smooth.
            n = min(count, 14)
            atr = (atr * (n - 1) + tr) / n
        count += 1
        state[market] = (count, weights, price, atr)
        executable = fold.validation.start < release < fold.validation.end
        emitted = row["intent"]
        if count < 27 or not executable or not cross:
            assert emitted is None
        else:
            assert emitted and emitted["max_bars"] == 48
            assert emitted["direction"] == ("LONG" if cross == 1 else "SHORT")
            assert math.isclose(emitted["stop_loss"], float(price - 2 * cross * atr), abs_tol=2e-12)
            assert math.isclose(emitted["take_profit"], float(price + 3 * cross * atr), abs_tol=2e-12)
            if market == "BBB":
                bbb_emissions.append((opened, count))
            metrics["signals"] += 1
    metrics["cohorts"].append({
        "fold": fold.fold_id, "paired_decision_rows": len(pairs),
        "decision_gap_cutoffs_ms": observed_gap,
        "bbb_first_after_gap_open_and_warm_count": next(
            (value for value in bbb_emissions if observed_gap and value[0] > GAP_OPEN), None),
    })


def report(root, lag, fixture):
    original = fixture.check_ema
    metrics = {"lag_ms": lag, "signals": 0, "cohorts": []}

    def check(decisions, fold, lag):
        independent_record(decisions, fold, lag, metrics)
        return original(decisions, fold, lag)

    fixture.check_ema = check
    try:
        metrics["original_fixture"] = asyncio.run(fixture.run(root, lag))
    finally:
        fixture.check_ema = original
    finances = json.loads((root / "result" / "financial.json").read_bytes())
    expected_keys = {(fold, factor, arm) for fold in "abc" for factor in (1., 1.5, 2.)
                     for arm in ("candidate", "ema", "take-all", "cash")}
    assert {(row["fold_id"], row["factor"], row["arm"]) for row in finances} == expected_keys
    assert len(finances) == len(expected_keys)
    assert all(row["replayed_markets"] == list(MARKETS) for row in finances)
    ema = Counter(deal["exit_reason"] for row in finances if row["arm"] == "ema" for deal in row["trades"])
    assert sum(ema.values()) == 36
    metrics["ema_exit_reasons"] = dict(ema)
    metrics["all_portfolios_selected_both_markets"] = True
    return metrics


if __name__ == "__main__":
    suite = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(suite))
    module = importlib.import_module("docs.engineering.evidence.p1d_nopush_recursive_ema")
    with TemporaryDirectory(dir=suite, prefix="exact-ema-audit-") as scratch:
        results = []
        for lag in (0, 1):
            root = Path(scratch) / str(lag)
            root.mkdir()
            results.append(report(root, lag, module))
    print(json.dumps(results, indent=2))
