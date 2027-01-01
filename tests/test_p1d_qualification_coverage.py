"""Join snapshot, as-of coverage and portfolio cohorts on retained two-market data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backtest.models import BacktestConfig
from research.access import ReadLease, authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Operation,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
    Span,
)
from research.datasets import DatasetStore, SourceRow
from research.qualification import (
    acquisition_coverage,
    historical_coverage,
    reconciled_coverage,
)
from research.registry import Registry
from research.replay import execution_projection
from tests.test_p1d_snapshots import FixtureSource

W = BAR_MS
MARKETS = ("AAA", "BBB")


def lease(operation: Operation, reference: SnapshotRef | None = None) -> ReadLease:
    source = SourceIdentity(name="coverage-fixture", venue="synthetic", network="testnet", retained_root="fixture-root")
    evidence = Span(start=0, end=9 * W)
    evaluation = Span(start=0, end=7 * W)
    windows = (ReadWindow(family="lifetime", event=Span(start=0, end=W), evidence=evidence),
               ReadWindow(family="trade", event=evaluation, evidence=evidence),
               ReadWindow(family="mark", event=evaluation, evidence=evidence),
               ReadWindow(family="funding", event=Span(start=0, end=8 * W), evidence=evidence))
    grant = ScopeGrant(
        grant_id="coverage", requester="owner", purpose="synthetic", source=source,
        operations=("snapshot", "run-development"), markets=MARKETS, evaluation=evaluation,
        windows=windows, closed_through_ms=7 * W, development_end_ms=9 * W, valid_until_ms=12 * W,
        snapshots=() if reference is None else (reference,),
    )
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester,
                    source=source, purpose=grant.purpose, markets=MARKETS, evaluation=evaluation,
                    windows=windows, snapshot=reference)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
    return authorize(plan, lambda: policy, operation, clock=lambda: 9 * W)


def records(adverse: bool) -> tuple[SourceRow, ...]:
    rows = []
    for market in MARKETS:
        damaged = adverse and market == "BBB"
        lives = ((0, 4 * W, "g1"), (5 * W, 8 * W, "g2")) if damaged else ((0, 8 * W, "g1"),)
        for start, end, generation in lives:
            rows.append(SourceRow("lifetime", market, 0, "generation", generation, 0, 0, 0, "visible",
                                  (start, end, generation, "listing-proof", None, None)))
        for offset in range(7):
            opened = offset * W
            closed = opened + W
            rows.append(SourceRow("trade", market, opened, "candle", f"trade-{offset}", closed, closed, closed,
                                  "visible", (100, 102, 98, 101, 10, 1_000, None, None, 1, "COMPLETE",
                                              1, 1, "native-trade", False, None, None)))
            availability = 8 * W if damaged and offset == 3 else closed
            rows.append(SourceRow("mark", market, opened, "candle", f"mark-{offset}", closed, closed, availability,
                                  "visible", (100, 102, 98, 101, "native", None, None)))
        for due, through in ((0, 2 * W), (2 * W, 3 * W), (3 * W, 5 * W), (5 * W, 8 * W)):
            rows.append(SourceRow("funding", market, due, "schedule", f"schedule-{due}", due, due, due,
                                  "visible", (None, None, None, "proved_schedule", through, due, None, None)))
            if not (damaged and due == 3 * W):
                rows.append(SourceRow("funding", market, due, "regular", f"rate-{due}", due, due, due,
                                      "visible", (.0001, 101., "reported", "regular_settlement", None, due, None, None)))
    return tuple(sorted(rows, key=SourceRow.sort_prefix))


@pytest.mark.asyncio
async def test_coverage_reconciles_two_markets_and_combined_asof_defects(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "registry.sqlite"
    writer = DatasetStore(Registry(db), tmp_path, "fixture-root", quota_bytes=1 << 29)
    grant = lease("snapshot")
    old = await writer.extract(grant, FixtureSource(grant.grant.source, records(True)), tmp_path / "old")
    repair = lease("snapshot", old)
    new = await writer.extract(repair, FixtureSource(repair.grant.source, records(False)), tmp_path / "repair", parent=old)
    assert old != new
    offline = DatasetStore(Registry(db), tmp_path, "fixture-root", quota_bytes=1 << 29)
    validation = Span(start=2 * W, end=6 * W)
    funding = Span(start=W, end=6 * W + 1)
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict")
    results = {}
    for name, reference in (("old", old), ("repair", new)):
        with offline.open_snapshot(lease("run-development", reference), reference) as snapshot:
            embedded = acquisition_coverage(snapshot)
            assert embedded["content_id"] == reference.content_id
            projection = execution_projection(
                snapshot.rows(), MARKETS, validation, config, adjudication_ms=7 * W,
                warmup_start_ms=W, funding_window=funding,
            )
            results[name] = historical_coverage(
                snapshot, projection, fold_id="registered-fold", markets=MARKETS, warm_start=W,
                funding=funding, cutoff=7 * W, mark=True,
            )
            assert acquisition_coverage(snapshot) == embedded
            if name == "repair":
                assert snapshot.manifest.parent == old
                with monkeypatch.context() as patch:
                    patch.setattr(snapshot, "coverage", lambda report=embedded: {**report, "audit_id": "incorrect"})
                    with pytest.raises(ResearchError, match="snapshot_integrity"):
                        acquisition_coverage(snapshot)
    assert results["old"].eligible_markets == ("AAA",)
    assert set(results["old"].exclusions["BBB"]) >= {
        "lifetime_or_generation_boundary", "mark_projection_mismatch", "funding_rate_unproved",
        "funding_projection_mismatch",
    }
    assert not results["old"].supported and results["repair"].supported
    assert results["old"].asof_coverage_sha256 != results["repair"].asof_coverage_sha256
    financial: list[dict[str, Any]] = [
        {"fold_id": "registered-fold", "factor": factor, "arm": arm, "requested_markets": MARKETS,
         "replayed_markets": MARKETS, "exclusions": {}}
        for factor in (1.0, 1.5, 2.0) for arm in ("candidate", "ema", "cash", "take-all")
    ]
    assert not reconciled_coverage([results["old"]], financial)
    assert reconciled_coverage([results["repair"]], financial)
    with_missing_market = [{**financial[0], "replayed_markets": ("AAA",)}, *financial[1:]]
    assert not reconciled_coverage([results["repair"]], with_missing_market)
    with_duplicate_arm = [financial[1], *financial[1:]]
    assert not reconciled_coverage([results["repair"]], with_duplicate_arm)
