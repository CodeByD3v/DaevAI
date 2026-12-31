"""Independent audit of retained synthetic cohort artifacts at e0680b1."""

import asyncio
import json
from collections import Counter, defaultdict
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence import p1d_mandatory_cohort_probe as fixture

H = 14_400_000


def close(actual, expected):
    assert isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-9), (actual, expected)


def audit_coverage(root):
    due_keys = (*range(0, 20, 2), *range(19, 36))
    for folder in ("bad", "fixed"):
        data = fixture.document(root / folder, "coverage.json")
        assert set(data["lifetime_history"]) == {"AAA", "BBB"}
        for market, history in data["lifetime_history"].items():
            disconnected = folder == "bad" and market == "BBB"
            expected = [(0, 16, "g1"), (18, 35, "g2")] if disconnected else [(0, 35, "g1")]
            assert [(item["listing_ms"] // H, item["delivery_ms"] // H, item["generation"])
                    for item in history] == expected
            assert all(item["status"] == "known" for item in history)

        assert len(data["candle_coverage"]) == 4
        for row in data["candle_coverage"]:
            assert row["window"]["family"] in ("trade", "mark")
            assert row["window"]["event"] == {"start": 0, "end": 35 * H}
            assert row["window"]["evidence"] == {"start": 0, "end": 39 * H}
            disconnected = folder == "bad" and row["market"] == "BBB"
            expected = [("verified_complete", 0, 16), ("out_of_lifetime", 16, 18),
                        ("verified_complete", 18, 35)] if disconnected else [("verified_complete", 0, 35)]
            assert [(item["state"], item["start_ms"] // H, item["end_ms"] // H)
                    for item in row["intervals"]] == expected
            assert row["expected"] == (33 if disconnected else 35)
            assert sum(item["count"] for item in row["intervals"]) == 35

        assert len(data["funding_inventory"]) == 2
        for row in data["funding_inventory"]:
            market = row["market"]
            assert row["expected"] is None
            assert row["unknown_schedule_intervals"] == [[36 * H, 37 * H]]
            records = row["due_records"]
            assert [item["due_ms"] for item in records] == [due * H for due in due_keys]
            assert [item["covered_until_ms"] for item in records] == [due * H for due in (*due_keys[1:], 36)]
            disrupted = folder == "bad" and market == "BBB"
            for period, item in zip(due_keys, records, strict=True):
                failures = {16: "missing_exact_rate", 18: "conflict", 19: "special"} if disrupted else {}
                assert item["state"] == failures.get(period, "exact_rate"), (period, item)
                expected_price = "reported" if market == "AAA" else "estimated"
                if disrupted and period in (16, 18):
                    expected_price = None
                assert item["price_source"] == expected_price, (period, item)
            assert row["totals"]["exact_rate"] == (24 if disrupted else 27)
    return {"candle_periods_checked": 280, "due_records_checked": 108, "known_generation_spans": 5}


def audit_costs(root):
    data = fixture.document(root / "fixed", "financial.json")
    assert {(row["fold_id"], row["factor"], row["arm"]) for row in data} == {
        (fold, factor, arm)
        for fold in ("a", "b", "c")
        for factor in (1., 1.5, 2.)
        for arm in ("candidate", "ema", "take-all", "cash")
    }
    assert all(row["requested_markets"] == row["replayed_markets"] == ["AAA", "BBB"]
               and row["exclusions"] == {} for row in data)
    by_path = defaultdict(dict)
    count = Counter()
    for row in data:
        factor = row["factor"]
        for item in row["trades"]:
            assert item["exit_reason"] in {"STOP", "EXPIRED", "END"}
            direction = 1 if item["direction"] == "LONG" else -1
            period = item["entry_time_ms"] // H
            opening = 100. + ((period + 3 * (item["symbol"] == "BBB")) % 17) / 5
            quantity = item["quantity"]
            executed_entry = opening * (1.0 + direction * .0005 * factor)
            executed_exit = item["execution_reference"] * (1.0 - direction * .0005 * factor)
            fees = (executed_entry + executed_exit) * quantity * .0005 * factor
            gross = direction * (executed_exit - executed_entry) * quantity
            close(item["entry_price"], executed_entry)
            close(item["exit_price"], executed_exit)
            close(item["fees"], fees)
            close(item["gross_pnl"], gross)
            close(item["net_pnl"], gross - fees - item["funding"])
            close(item["r_multiple"], item["net_pnl"] / item["risk_amount"])
            key = (row["fold_id"], row["arm"], item["symbol"], item["entry_time_ms"])
            by_path[key][factor] = quantity
            count[str(factor)] += 1
        assert row["equity"][0][1] == 10_000.
        close(row["equity"][-1][1], 10_000. + fsum(item["net_pnl"] for item in row["trades"]))
    different_sizes = sum(len(arms) == 3 and len(set(arms.values())) > 1 for arms in by_path.values())
    assert different_sizes > 0
    return {"verified_trade_cash_ledgers": dict(count), "size_divergence_cohorts": different_sizes,
            "terminal_equity_arms": len(data)}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-cohort-independent-") as tmp:
        root = Path(tmp)
        result = asyncio.run(fixture.run(root))
        result["independent_coverage"] = audit_coverage(root)
        result["independent_costs"] = audit_costs(root)
        print(json.dumps(result, indent=2))
