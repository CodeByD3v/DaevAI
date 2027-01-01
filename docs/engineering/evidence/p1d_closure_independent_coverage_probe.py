"""Reproduce how the registered coordinator handles a local two-market coverage defect."""
import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from research.contracts import (
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    TrialPlan,
)
from research.datasets import SourceRow
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import Coordinator, StudyDesign, _SyntheticSource, runtime_identity
from tests.test_p1d_runner import FAMILY, PIN, W, span
from tests.test_p1d_snapshots import FixtureSource


async def run_case(root: Path, case: str) -> dict:
    root.mkdir()
    clock = lambda: 38 * W
    source = SourceIdentity(name="adjudication-fixture", venue="synthetic", network="testnet", retained_root="review")
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="mark", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="funding", event=span(0, 36), evidence=span(0, 38)),
    )
    grant = ScopeGrant(
        grant_id="snapshot", requester="fixture-owner", source=source, purpose="synthetic",
        operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 34), windows=windows,
        development_end_ms=38 * W, closed_through_ms=34 * W, valid_until_ms=50 * W,
    )
    rows = []
    for window in windows:
        async for row in _SyntheticSource(grant).rows(window):
            if row.symbol == "BBB" and row.event_ms == 15 * W and row.family == "mark" and case == "missing-native-mark":
                continue
            rows.append(row)
            if row.family == "funding":
                rows.append(SourceRow(
                    "funding", row.symbol, row.event_ms, "schedule", f"schedule-{row.event_ms}",
                    row.observed_ms, row.received_ms, row.available_ms, row.availability_ref,
                    (None, None, None, "proved_schedule", row.event_ms + 2 * W, row.event_ms, None, None),
                ))
            if row.symbol == "BBB" and row.event_ms == 15 * W and row.family == "trade" and case == "equal-time-conflict":
                # Distinct proved record IDs, identical eligible evidence clocks. Both price rows satisfy the
                # canonical structural/quality checks. No explicit supersession resolves the competing versions.
                alt = (*row.payload[:3], float(str(row.payload[3])) + .25, *row.payload[4:])
                rows.append(replace(row, record_id="unresolved-revision", payload=alt))
    active = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    registry = Registry(root / "registry.sqlite", clock=clock)
    provider = FixtureSource(source, tuple(sorted(rows, key=SourceRow.sort_prefix)))
    coordinator = Coordinator(registry, root, "review", lambda: active[0], clock=clock,
                              quota_bytes=1 << 30, sources={source: provider})
    snapshot = await coordinator.snapshot("snapshot", root / "dataset")
    run_grant = grant.model_copy(update={"grant_id": "replay", "operations": ("plan", "run-development", "verify"),
                                         "snapshots": (snapshot,)})
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, run_grant), protected=())
    design = StudyDesign(
        runtime_sha256=runtime_identity(), adjudication_ms=37 * W, profile_id="synthetic",
        timing_evidence_ref=None, required_features=(),
        inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999, alpha=.05, seed=6,
                                plausibility_sha256=PIN),
        minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20, power_window=span(34, 44),
    )
    folds = FoldDesign(mode="expanding", reuse_validation=True, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 4), validation=span(6, 12)),
        Fold(fold_id="b", train=span(0, 12), validation=span(14, 20)),
        Fold(fold_id="c", train=span(0, 20), validation=span(22, 28)),
    ))
    assert folds.folds[1].validation.start < 15 * W < folds.folds[1].validation.end
    registration = Registration(
        registration_id="review", owner_approval="owner", independent_reviewer="reviewer",
        hypothesis="synthetic-only", registered_ms=0, purpose="synthetic",
        grant_sha256=run_grant.sha256, dataset_sha256=snapshot.manifest_sha256, replay_sha256=design.sha256,
        policy_sha256=active[0].sha256, specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=40 * W,
        candidate_budget=Budget(configurations=1, fits=0, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0, folds=folds,
    )
    registry.register(registration)
    registry.enroll_design(registration.registration_id, design.canonical_bytes)
    registry.enroll_trial(TrialPlan(trial_id="trial", registration_id="review", configuration_sha256=design.sha256,
                                   kind="candidate", units=Budget(configurations=1, fits=0, evaluations=27)))
    assert len(coordinator.plan("review").folds) == 3
    out = root / "report"
    error = None
    release = None
    try:
        result = await asyncio.to_thread(coordinator.run_development, "review", "trial", snapshot.acquisition_id, out)
    except ResearchError as exc:
        error = exc.reason
    except OSError as exc:
        error = type(exc).__name__
    else:
        release = await asyncio.to_thread(coordinator.verify, "review", result.run_id)
    with coordinator.store.open_snapshot(coordinator._lease(run_grant, "run-development", snapshot), snapshot) as observed:
        coverage = observed.coverage()
    assert isinstance(coverage, dict)
    layout = sorted(path.name for path in out.iterdir()) if out.exists() else []
    qualification = json.loads((out / "qualification.json").read_bytes()) if "qualification.json" in layout else {}
    financial = json.loads((out / "financial.json").read_bytes()) if "financial.json" in layout else []
    return {
        "case": case, "error": error, "layout": layout,
        "financial_scopes": [
            {"fold_id": row["fold_id"], "arm": row["arm"], "factor": row["factor"],
             "requested": row["requested_markets"], "replayed": row["replayed_markets"],
             "exclusions": row["exclusions"]} for row in financial
        ],
        "leftover_verified_scratch": len(list(root.glob("verified-*"))),
        "publication_verified": release is not None,
        "ledger": [(event.state, event.reason) for event in registry.trials("review")],
        "raw_coverage_statuses": [{
            "family": item["window"]["family"], "market": item["market"], "totals": item["totals"],
        } for item in coverage["candle_coverage"]],
        "fold_coverage": [{
            "id": item["fold_id"], "requested": item["requested_markets"], "eligible": item["eligible_markets"],
            "exclusions": item["exclusions"],
        } for item in qualification.get("historical_coverage", [])],
    }


async def main() -> None:
    with TemporaryDirectory(prefix="p1d-coverage-review-", ignore_cleanup_errors=True) as tmp:
        output = [await run_case(Path(tmp) / case, case)
                  for case in ("complete", "missing-native-mark", "equal-time-conflict")]
    print(json.dumps({"revision": sys.argv[1],
                      "runtime": sys.version, "results": output}, indent=2))

    complete, missing, conflict = output
    assert complete["ledger"][-1][0] == "RECORDED" and len(complete["fold_coverage"]) == 3
    assert all(row["eligible"] == ["AAA", "BBB"] for row in complete["fold_coverage"])
    if len(sys.argv) > 2 and sys.argv[2] == "--assert-arms":
        expected = {(fold, factor, arm) for fold in ("a", "b", "c") for factor in (1., 1.5, 2.)
                    for arm in ("cash", "candidate", "ema", "take-all")}
        scopes = complete["financial_scopes"]
        assert len(scopes) == len(expected) == 36
        assert {(row["fold_id"], row["factor"], row["arm"]) for row in scopes} == expected
        assert all(row["requested"] == row["replayed"] == ["AAA", "BBB"] and not row["exclusions"] for row in scopes)
        assert not missing["financial_scopes"] and not conflict["financial_scopes"]
    assert missing["ledger"][-1] == ("INSUFFICIENT", "mark_coverage") and missing["publication_verified"]
    if sys.argv[1].startswith("2e6361a"):
        assert missing["fold_coverage"] == []
        assert conflict["ledger"][-1] in (("ERROR", "execution_conflict"), ("ERROR", "execution_error"))
        assert not conflict["publication_verified"]
    else:
        for case, reason in ((missing, "mark_coverage"), (conflict, "execution_conflict")):
            assert case["ledger"][-1] == ("INSUFFICIENT", reason)
            assert case["publication_verified"] and case["leftover_verified_scratch"] == 0
            assert "financial.json" not in case["layout"] and "inference.json" not in case["layout"]
            assert [row["id"] for row in case["fold_coverage"]] == ["a", "b", "c"]
            assert case["fold_coverage"][1]["eligible"] == ["AAA"]
            assert reason in case["fold_coverage"][1]["exclusions"]["BBB"]


if __name__ == "__main__":
    asyncio.run(main())
