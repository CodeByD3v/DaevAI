"""Check registered joint workload limits before opening synthetic payloads."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pytest import MonkeyPatch

from research.contracts import (
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
)
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import Coordinator, StudyDesign, runtime_identity
from tests.test_p1d_runner import FAMILY, PIN, W, span

CASES = (
    ("joint-57", 57, 2100, 0, 90, 0, None, None),
    ("joint-57-warmup", 57, 2100, 2, 90, 0, None, None),
    ("joint-57-balanced", 57, 2100, 1, 91, 0, None, None),
    ("joint-57-overflow", 57, 2100, 2, 91, 0, None, "replay_candle_limit"),
    ("joint-51-long-warmup", 51, 2100, 256, 90, 0, None, None),
    ("joint-52-overflow", 52, 2100, 256, 90, 0, None, "replay_candle_limit"),
    ("full-240", 519, 240, 0, 0, 0, None, None),
    ("full-241", 519, 240, 0, 1, 0, None, "replay_candle_limit"),
    ("padded-funding", 57, 2100, 1, 91, 2, None, None),
    ("asymmetric-left", 57, 2100, 1, 91, 2, "left", "scope_denied"),
    ("asymmetric-right", 57, 2100, 1, 91, 2, "right", "scope_denied"),
)


def verify(root: Path) -> list[dict[str, int | str]]:
    registry = Registry(root / "planning.sqlite", clock=lambda: 1)
    source = SourceIdentity(name="capacity-canary", venue="synthetic", network="testnet", retained_root="quota")
    reference = SnapshotRef(acquisition_id="scope-only", content_id=PIN, manifest_sha256=PIN)
    runtime_id = runtime_identity()
    reports: list[dict[str, str | int]] = []
    for name, markets, periods, warmup, padding, funding, shortened, expected_error in CASES:
        begin = 300
        end = begin + periods
        folds = FoldDesign(
            mode="expanding", reuse_validation=True, embargo_ms=0, warmup_periods=warmup,
            candle_padding_periods=padding, funding_padding_ms=funding * W,
            folds=(
                Fold(fold_id="a", train=span(256, 280), validation=span(begin, end)),
                Fold(fold_id="b", train=span(256, 284), validation=span(end + 4, end + 10)),
                Fold(fold_id="c", train=span(256, 288), validation=span(end + 14, end + 20)),
            ),
        )
        visible = span(0, end + 270)
        funding_start = begin - funding + int(shortened == "left")
        funding_end = end + 20 + max(1, funding) - int(shortened == "right")
        windows = (
            ReadWindow(family="trade", event=span(0, end + 20 + padding), evidence=visible),
            ReadWindow(family="mark", event=span(0, end + 20 + padding), evidence=visible),
            ReadWindow(family="funding", event=span(funding_start, funding_end), evidence=visible),
        )
        grant = ScopeGrant(
            grant_id=name, requester="fixture-owner", purpose="synthetic", source=source,
            operations=("plan", "snapshot", "run-development"), markets=tuple(f"S{i:04d}" for i in range(markets)),
            evaluation=span(256, end + 20), snapshots=(reference,), windows=windows,
            closed_through_ms=(end + 20 + padding) * W, development_end_ms=visible.end, valid_until_ms=visible.end,
        )
        policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
        def active_policy(current: ActivePolicy = policy) -> ActivePolicy:
            return current

        coordinator = Coordinator(registry, root, "quota", active_policy, quota_bytes=1 << 30, clock=lambda: 1)
        study = StudyDesign(runtime_sha256=runtime_id, adjudication_ms=(end + 21 + padding) * W,
                            profile_id="capacity-test", timing_evidence_ref="synthetic-default",
                            required_features=("close_return_1.v1",),
                            inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                    alpha=.05, seed=19, plausibility_sha256=PIN),
                            minimum_effect=.001, target_power=.8, max_report_bytes=1 << 20)
        record = Registration(
            registration_id=name, owner_approval="synthetic-owner", independent_reviewer="fixture-review",
            hypothesis="capacity fixture", registered_ms=0, purpose="synthetic", grant_sha256=grant.sha256,
            dataset_sha256=reference.manifest_sha256, replay_sha256=study.sha256, policy_sha256=policy.sha256,
            specification_sha256=PIN, endpoint="paired-return", deadline_ms=visible.end, folds=folds,
            candidate_budget=Budget(configurations=1, fits=0, evaluations=27),
            control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
        )
        registry.register(record)
        registry.enroll_design(name, study.canonical_bytes)
        reads: list[str] = []

        def forbid_read(*args, calls=reads, **kwargs):
            calls.append("payload")
            raise AssertionError("Planning reached a payload")

        with MonkeyPatch.context() as patch:
            patch.setattr(coordinator.store, "open_snapshot", forbid_read)
            patch.setattr(coordinator, "_source", forbid_read)
            coordinator._snapshot_lease(name).recheck()
            try:
                coordinator.plan(name)
                outcome = "ADMITTED"
            except ResearchError as error:
                outcome = error.reason
            assert outcome == (expected_error or "ADMITTED"), (name, outcome)
            if expected_error:
                try:
                    coordinator.run_development(name, "preflight-only", reference.acquisition_id, root / name)
                except ResearchError as error:
                    assert error.reason == expected_error
                else:
                    raise AssertionError("Rejected plan started a trial")
        assert not reads and not registry.trials(name)
        rows = sum(2 * (periods + warmup + padding) for _ in range(markets))
        reports.append({"case": name, "independent_candle_count": rows, "status": outcome, "payload_calls": len(reads)})
    return reports


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-capacity-oracle-") as directory:
        print(json.dumps(verify(Path(directory)), indent=2))
