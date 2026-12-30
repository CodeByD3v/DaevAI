"""Reproduce how the registered coordinator handles a local two-market coverage defect."""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.contracts import (
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    Freeze,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    TrialPlan,
)
from research.datasets import SourceRow
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import (
    Coordinator,
    DevelopmentPowerBasis,
    StudyDesign,
    _SyntheticSource,
    runtime_identity,
)
from tests.test_p1d_runner import FAMILY, PIN, W, span
from tests.test_p1d_snapshots import FixtureSource


async def run_case(root: Path, case: str) -> dict:
    root.mkdir()
    now = [38 * W]
    clock = lambda: now[0]
    source = SourceIdentity(name="adjudication-fixture", venue="synthetic", network="testnet", retained_root="review")
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="mark", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="funding", event=span(0, 36), evidence=span(0, 38)),
    )
    grant = ScopeGrant(
        grant_id="snapshot", requester="fixture-owner", source=source, purpose="qualified_development",
        operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 34), windows=windows,
        development_end_ms=38 * W, closed_through_ms=34 * W, valid_until_ms=100 * W,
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
        timing_evidence_ref="review-timing", required_features=(),
        inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999, alpha=.05, seed=6,
                                plausibility_sha256=PIN),
        minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20, power_window=span(34, 44),
    )
    folds = FoldDesign(mode="expanding", reuse_validation=True, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 4), validation=span(6, 14)),
        Fold(fold_id="b", train=span(0, 12), validation=span(14, 22)),
        Fold(fold_id="c", train=span(0, 20), validation=span(22, 30)),
    ))
    assert folds.folds[1].validation.start < 15 * W < folds.folds[1].validation.end
    registration = Registration(
        registration_id="review", owner_approval="owner", independent_reviewer="reviewer",
        hypothesis="synthetic-only", registered_ms=0, purpose=grant.purpose,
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

    assert release is not None and error is None
    assert registry.trials("review")[-1].state == "RECORDED"

    # The power basis is the genuine hash-verified six-column output of the
    # three preceding two-market development folds. The holdout below is an
    # empty synthetic interval with a callback witness, never actual data.
    basis = DevelopmentPowerBasis(
        registration_id="review", run_id=result.run_id, dataset_sha256=registration.dataset_sha256,
        report_projection_sha256=result.projection_sha256,
        paired_returns_sha256=digest((out / "paired-returns.json").read_bytes()),
        reviewed_ms=39 * W, independent_review_ref="review", plausibility_sha256=PIN, stationarity="supported",
    )
    next_source = source.model_copy(update={"name": "underpower-canary", "venue": "non-synthetic-admission-canary"})
    next_windows = (
        ReadWindow(family="lifetime", event=span(40, 41), evidence=span(40, 76)),
        ReadWindow(family="trade", event=span(40, 74), evidence=span(40, 76)),
        ReadWindow(family="mark", event=span(50, 74), evidence=span(50, 76)),
        ReadWindow(family="funding", event=span(50, 76), evidence=span(50, 76)),
    )
    prospective = ScopeGrant(
        grant_id="prospective", requester=grant.requester, source=next_source, purpose="qualified_prospective",
        operations=("evaluate-frozen",), markets=("AAA", "BBB"), evaluation=span(50, 74), windows=next_windows,
        development_end_ms=50 * W, closed_through_ms=74 * W, valid_until_ms=90 * W,
    )
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, run_grant, prospective),
                             protected=(prospective.evaluation,))
    next_design = design.model_copy(update={
        "adjudication_ms": 75 * W, "timing_evidence_ref": "review-timing",
        "power_window": prospective.evaluation, "power_basis": basis, "minimum_effect": .10,
    })
    next_folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=0, folds=(
        Fold(fold_id="d", train=span(41, 43), validation=span(50, 58)),
        Fold(fold_id="e", train=span(41, 45), validation=span(58, 66)),
        Fold(fold_id="f", train=span(41, 47), validation=span(66, 74)),
    ))
    next_record = Registration(
        registration_id="underpowered", owner_approval="owner", independent_reviewer="reviewer",
        hypothesis="synthetic-only", registered_ms=41 * W, purpose=prospective.purpose,
        grant_sha256=prospective.sha256, dataset_sha256=PIN, replay_sha256=next_design.sha256,
        policy_sha256=active[0].sha256, specification_sha256=PIN, endpoint="mean-paired-return",
        deadline_ms=76 * W, folds=next_folds,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )
    registry.register(next_record)
    registry.enroll_design(next_record.registration_id, next_design.canonical_bytes)
    frozen_ms = 49 * W
    freeze = Freeze(
        freeze_id="power-canary", registration_id=next_record.registration_id,
        registration_sha256=next_record.sha256, grant_sha256=prospective.sha256,
        evaluation=prospective.evaluation, frozen_ms=frozen_ms,
        candidate_sha256=digest(canonical_json(("engineering-fixture.v1", next_design.runtime_sha256))),
        evaluation_code_sha256=next_design.runtime_sha256,
        unseen_evidence_sha256=digest(canonical_json(("synthetic-unseen-fixture.v1", prospective.sha256, frozen_ms))),
        release_sha256=digest(canonical_json(("decision.json", "synthetic-frozen-replay.v1"))),
    )
    registry.approve_freeze(freeze)
    attempted = []

    class EmptyWitness:
        identity = next_source

        @asynccontextmanager
        async def open(self, lease):
            lease.require_payload()
            attempted.append("open")
            raise ResearchError("witness_source_open")
            yield

    now[0] = 77 * W
    next_coordinator = Coordinator(registry, root, "review", lambda: active[0], clock=clock,
                                   quota_bytes=1 << 30, sources={next_source: EmptyWitness()})
    lease = next_coordinator._lease(prospective, "evaluate-frozen")
    before = json.loads((out / "qualification.json").read_bytes())["gates"]
    if "--reject" in sys.argv:
        with patch("research.runner.verify", side_effect=AssertionError("prior report opened before source check")):
            try:
                next_coordinator._development_power(next_record, next_design, lease, freeze=freeze)
            except ResearchError as rejected:
                assert rejected.reason == "invalid_power_basis"
            else:
                raise AssertionError("synthetic prior report qualified non-synthetic consumer")
        assert before["coverage"] and before["synthetic"] and attempted == []
        return {"qualified_development_source": grant.source.venue, "qualification_coverage": before["coverage"],
                "qualification_synthetic": before["synthetic"], "consumer_source": prospective.source.venue,
                "source_callbacks": attempted, "status": "REJECTED", "reason": "invalid_power_basis",
                "prior_report_reads": 0}
    power = next_coordinator._development_power(next_record, next_design, lease, freeze=freeze)

    assert before["coverage"] and before["synthetic"]
    assert power["status"] == "AVAILABLE", power
    comparisons = power["comparisons"]
    assert isinstance(comparisons, tuple) and comparisons, "prior variances did not reach the planner"
    assert attempted == []
    return {"qualified_development_source": grant.source.venue, "qualification_coverage": before["coverage"],
            "qualification_synthetic": before["synthetic"], "consumer_source": prospective.source.venue,
            "planned_usable_periods": power["planned_usable_periods"], "required_periods": power["required_periods"],
            "variance_calculations": len(comparisons), "source_callbacks": attempted,
            "status": power["status"]}


async def main() -> None:
    with TemporaryDirectory(prefix="p1d-synthetic-power-", ignore_cleanup_errors=True) as tmp:
        output = await run_case(Path(tmp) / "case", "complete")
    print(json.dumps({"revision": sys.argv[1], "runtime": sys.version, **output}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
