
"""Reproduce the required quote-volume defect through a registered synthetic study."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence import p1d_mandatory_cohort_probe as fixture
from research.contracts import ScopeGrant
from research.datasets import SourceRow

EVENT_MS = 10 * fixture.W


async def verify(root: Path, *, repaired: bool) -> dict[str, object]:
    original_source = fixture.source_rows
    control_root = root / "control"
    control_root.mkdir()
    control = await fixture.run(control_root)
    assert control["statuses"] == ["INSUFFICIENT", "RECORDED", "RECORDED"]
    assert control["cohorts"] == 36

    async def malformed_volume(grant: ScopeGrant, *, damage: bool) -> tuple[SourceRow, ...]:
        valid = await original_source(grant, damage=damage)
        if damage:
            return valid
        affected = [item for item in valid
                    if (item.family, item.symbol, item.event_ms) == ("trade", "AAA", EVENT_MS)]
        assert len(affected) == 1 and float(str(affected[0].payload[5])) > 0
        return tuple(
            replace(row, payload=(*row.payload[:5], -1000, *row.payload[6:])) if row == affected[0] else row
            for row in valid
        )

    adverse_root = root / "adverse"
    adverse_root.mkdir()
    fixture.source_rows = malformed_volume
    try:
        try:
            await fixture.run(adverse_root)
        except AssertionError:
            if not repaired:
                raise
    finally:
        fixture.source_rows = original_source

    report = adverse_root / "fixed"
    coverage = fixture.document(report, "coverage.json")
    qualified = fixture.document(report, "qualification.json")
    interval = next(
        item
        for view in coverage["candle_coverage"]
        if view["market"] == "AAA" and view["window"]["family"] == "trade"
        for item in view["intervals"]
        if item["start_ms"] <= EVENT_MS < item["end_ms"]
    )
    decision = fixture.document(report, "decision.json")
    status = decision["status"]
    gated = qualified.get("gates", {}).get("coverage")
    financial = report / "financial.json"
    affected_folds = {fold["fold_id"]: fold["exclusions"]["AAA"]
                      for fold in qualified["historical_coverage"] if "AAA" in fold["exclusions"]}
    if repaired:
        assert interval["state"] == "incomplete"
        assert decision == {"status": "INSUFFICIENT", "reason": "execution_coverage"}
        assert gated is None and not financial.exists()
        assert affected_folds and all(
            set(reasons) >= {"execution_coverage", "trade_coverage", "trade_projection_mismatch"}
            for reasons in affected_folds.values()
        )
        for folder in ("fixed", "no-price"):
            run = adverse_root / folder
            assert fixture.document(run, "decision.json")["status"] == "INSUFFICIENT"
            assert not (run / "financial.json").exists()
    else:
        assert interval["state"] == "verified_complete"
        assert status == "RECORDED" and gated is True and financial.exists()
        assert len(fixture.document(report, "financial.json")) == 36 and not affected_folds
    return {
        "changed": {"market": "AAA", "open_ms": EVENT_MS, "field": "quote_volume", "new_value": -1000},
        "control_financial_arms": control["cohorts"],
        "adverse_interval_state": interval["state"],
        "adverse_status": status,
        "adverse_reason": decision.get("reason"),
        "adverse_coverage_gate": gated,
        "adverse_financial_published": financial.exists(),
        "affected_folds": affected_folds,
        "real_data": 0,
        "official_seeds": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-repaired", action="store_true")
    arguments = parser.parse_args()
    with TemporaryDirectory(prefix="p1d-bad-quote-volume-") as directory:
        result = asyncio.run(verify(Path(directory), repaired=arguments.expect_repaired))
        print(json.dumps(result, indent=2))
