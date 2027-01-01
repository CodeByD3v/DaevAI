"""Independent liquidation and maker/taker funding sensitivity witness."""

import asyncio
import json
from collections import Counter
from dataclasses import replace
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence import p1d_mandatory_cohort_probe as fixture

H = 14_400_000
COUNTS: Counter[str] = Counter()
BASE_ROWS = fixture.source_rows


def equal(left, right):
    assert isclose(left, right, rel_tol=1e-12, abs_tol=1e-9), (left, right)


async def stress_rows(grant, *, damage):
    rows = []
    for row in await BASE_ROWS(grant, damage=damage):
        if row.family in {"trade", "mark"} and row.symbol == "BBB" and row.event_ms == 10 * H:
            row = replace(row, payload=(*row.payload[:2], 40., *row.payload[3:]))
        if row.family == "trade" and row.symbol == "AAA" and row.event_ms == 24 * H:
            row = replace(row, payload=(row.payload[0], 120., *row.payload[2:]))
        rows.append(row)
    return tuple(rows)


def audit(financial, alternatives, fixture_rows):
    lookup = {(row["fold_id"], row["factor"], row["arm"]): row for row in alternatives}
    closes = {(row.family, row.symbol, row.event_ms + H): float(str(row.payload[3]))
              for row in fixture_rows if row.family in {"trade", "mark"} and row.record_id != "late-amendment"}
    due = [p * H for p in (*range(0, 20, 2), *range(19, 36))]
    count = 0
    for arm in financial:
        factor = arm["factor"]
        alternative = lookup.get((arm["fold_id"], factor, arm["arm"]))
        results = []
        exact_prices = estimates = 0
        for item in arm["trades"]:
            market = item["symbol"]
            quantity = item["quantity"]
            entry_stamp, exit_stamp = item["entry_time_ms"], item["exit_time_ms"]
            exit_reason = item["exit_reason"]
            direction = 1 if item["direction"] == "LONG" else -1
            opening = 100. + ((entry_stamp // H + 3 * (market == "BBB")) % 17) / 5
            entry = opening * (1 + direction * factor * .0005)
            reference = item["execution_reference"]
            if exit_reason == "LIQUIDATED":
                assert item["trigger_source"] == "mark"
                exit_price, exit_fee = reference, reference * quantity * .005
            elif exit_reason == "TARGET":
                exit_price, exit_fee = reference, reference * quantity * factor * .0002
            else:
                exit_price = reference * (1 - direction * factor * .0005)
                exit_fee = exit_price * quantity * factor * .0005
            fees = entry * quantity * factor * .0005 + exit_fee
            equal(entry, item["entry_price"])
            equal(exit_price, item["exit_price"])
            equal(fees, item["fees"])
            funding_end = item["exit_boundary_ms"] if item["trigger_kind"] == "open_observation" else exit_stamp
            dates = [stamp for stamp in due if entry_stamp < stamp <= funding_end]
            if market == "AAA":
                booked = revised = len(dates) * direction * quantity * .001 * 111.
                exact_prices += len(dates)
            else:
                booked = direction * quantity * .001 * fsum(closes["trade", market, stamp] for stamp in dates)
                revised = direction * quantity * .001 * fsum(closes["mark", market, stamp] for stamp in dates)
                estimates += len(dates)
            raw = direction * (exit_price - entry) * quantity
            net = raw - fees - booked
            alt_net = raw - fees - revised
            if exit_reason == "LIQUIDATED":
                floor = -quantity * entry / 3.
                assert net < floor
                if dates and market == "BBB":
                    COUNTS["capped_liquidations_with_estimates"] += 1
                    assert booked != revised
                net, alt_net = max(net, floor), max(alt_net, floor)
            equal(booked, item["funding"])
            equal(net, item["net_pnl"])
            equal(net + fees + booked, item["gross_pnl"])
            results.append((booked, revised, net, alt_net, fees))
            COUNTS[f"{factor}-{exit_reason}"] += 1
            if alternative is not None:
                count += 1
        equal(arm["equity"][-1][1], 10_000 + fsum(net for _, _, net, _, _ in results))
        if alternative is not None:
            assert alternative["status"] == "AVAILABLE", alternative
            assert alternative["exact_prices"] == exact_prices
            assert alternative["estimated_prices"] == estimates
            actual = tuple(alternative[field] for field in ("booked_funding", "alternative_funding",
                                                            "booked_net", "alternative_net", "fees"))
            for amount, expected in zip(actual, (fsum(col) for col in zip(*results)) if results else (0,) * 5,
                                        strict=True):
                equal(amount, expected)
            equal(alternative["equity"][-1][1], 10_000 + fsum(net for _, _, _, net, _ in results))
    for factor in (1., 1.5, 2.):
        assert COUNTS[f"{factor}-LIQUIDATED"] > 0, COUNTS
        assert COUNTS[f"{factor}-TARGET"] > 0, COUNTS
    assert COUNTS["capped_liquidations_with_estimates"] > 0, COUNTS
    return count


if __name__ == "__main__":
    fixture.source_rows = stress_rows
    fixture.compare_funding = audit
    with TemporaryDirectory(prefix="p1d-liquidation-cohort-audit-") as tmp:
        result = asyncio.run(fixture.run(Path(tmp)))
        result["independent_stress_counts"] = dict(sorted(COUNTS.items()))
        print(json.dumps(result, indent=2))
