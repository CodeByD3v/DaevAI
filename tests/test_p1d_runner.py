"""Credential-free development and frozen lifecycle checks."""

import json
import sqlite3
from pathlib import Path

import pytest

from research.contracts import (
    BAR_MS,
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
    Span,
    TrialPlan,
)
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import Coordinator, StudyDesign, runtime_identity

W = BAR_MS
PIN = "c" * 64
FAMILY = ("cash-base", "ema-base", "take-all-base", "cash-stress", "ema-stress", "take-all-stress")


def span(a: int, b: int) -> Span:
    return Span(start=a * W, end=b * W)


@pytest.mark.asyncio
async def test_synthetic_lifecycle_reproduces_without_source_fallback(tmp_path: Path, monkeypatch) -> None:
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 3 * W)
    source = SourceIdentity(name="staged", venue="synthetic", network="testnet", retained_root="owner-root")
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="mark", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="funding", event=span(0, 36), evidence=span(0, 38)),
    )
    grant = ScopeGrant(grant_id="snapshot", requester="fixture-owner", purpose="synthetic", source=source,
                       operations=("snapshot",), markets=("AAA",), evaluation=span(0, 34), windows=windows,
                       development_end_ms=38 * W, closed_through_ms=34 * W, valid_until_ms=50 * W)
    active = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    coordinator = Coordinator(registry, tmp_path, "owner-root", lambda: active[0],
                              quota_bytes=1 << 30, clock=lambda: 3 * W)
    snapshot = await coordinator.snapshot("snapshot", tmp_path / "bundle")
    run_grant = grant.model_copy(update={"grant_id": "replay", "operations": ("plan", "run-development", "verify"),
                                         "snapshots": (snapshot,)})
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, run_grant), protected=())
    design = StudyDesign(runtime_sha256=runtime_identity(), adjudication_ms=37 * W,
                         profile_id="synthetic", timing_evidence_ref=None, required_features=(),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                 alpha=.05, seed=6, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.80, max_report_bytes=8 << 20)
    folds = FoldDesign(mode="expanding", reuse_validation=True, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 4), validation=span(6, 12)),
        Fold(fold_id="b", train=span(0, 12), validation=span(14, 20)),
        Fold(fold_id="c", train=span(0, 20), validation=span(22, 28)),
    ))
    registration = Registration(
        registration_id="fixture", owner_approval="directive", independent_reviewer="reviewer",
        hypothesis="engineering-only", registered_ms=0, purpose="synthetic", grant_sha256=run_grant.sha256,
        dataset_sha256=snapshot.manifest_sha256, replay_sha256=design.sha256, policy_sha256=active[0].sha256,
        specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=40 * W,
        candidate_budget=Budget(configurations=2, fits=0, evaluations=54),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0, folds=folds,
    )
    registry.register(registration)
    registry.enroll_design(registration.registration_id, design.canonical_bytes)
    for index in range(2):
        registry.enroll_trial(TrialPlan(trial_id=f"trial{index}", registration_id="fixture",
                                       configuration_sha256=design.sha256, kind="candidate",
                                       units=Budget(configurations=1, fits=0, evaluations=27)))
    assert len(coordinator.plan("fixture").folds) == 3
    gap_windows = tuple(window for window in windows if window.family != "trade") + (
        ReadWindow(family="trade", event=span(0, 8), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(10, 34), evidence=span(0, 38)),
    )
    gap_grant = run_grant.model_copy(update={"windows": gap_windows})
    original_policy = active[0]
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, gap_grant), protected=())
    gap_lease = coordinator._lease(gap_grant, "plan")
    with monkeypatch.context() as patch:
        patch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("planner opened an input"))
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator._plan(registration, gap_lease, design)
    active[0] = original_policy
    with monkeypatch.context() as patch, registry.replay_worker():
        patch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("busy worker opened an input"))
        with pytest.raises(ResearchError, match="replay_worker_busy"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert registry.trials("fixture") == ()
    first = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
    second = coordinator.run_development("fixture", "trial1", snapshot.acquisition_id, tmp_path / "run1")
    assert first.projection_sha256 == second.projection_sha256
    first_path = tmp_path / "run0" / "run-manifest.json"
    second_path = tmp_path / "run1" / "run-manifest.json"
    original, replacement = first_path.read_bytes(), second_path.read_bytes()
    assert digest(original) != digest(replacement)
    monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("verify opened an input"))
    assert coordinator.verify("fixture", first.run_id)["projection_sha256"] == first.projection_sha256
    for field, value in (("snapshot", {"acquisition_id": "altered"}), ("trial_id", "altered"),
                         ("access_scope_sha256", "0" * 64), ("utc_ms", 0)):
        manifest = json.loads(original)
        manifest["operation"][field] = value
        first_path.write_bytes(canonical_json(manifest))
        with pytest.raises(ResearchError, match="report_integrity"):
            coordinator.verify("fixture", first.run_id)
    first_path.write_bytes(replacement)
    with pytest.raises(ResearchError, match="report_integrity"):
        coordinator.verify("fixture", first.run_id)


@pytest.mark.parametrize("failure", (None, "before_commit", "after_commit"))
def test_frozen_entrypoint_releases_only_the_authorized_fixture_report(tmp_path: Path, monkeypatch, failure) -> None:
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 9 * W)
    source = SourceIdentity(name="synthetic-holdout", venue="synthetic", network="testnet",
                            retained_root="owner-root")
    period = span(5, 8)
    window = ReadWindow(family="trade", event=period, evidence=period)
    grant = ScopeGrant(grant_id="frozen", requester="fixture-evaluator", purpose="qualified_prospective",
                       source=source, operations=("evaluate-frozen",), markets=("AAA",), evaluation=period,
                       windows=(window,), development_end_ms=5 * W, closed_through_ms=8 * W, valid_until_ms=12 * W)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=(period,))
    registry.register(record := Registration(
        registration_id="frozen-study", owner_approval="fixture", independent_reviewer="fixture-review",
        hypothesis="synthetic fixture", purpose=grant.purpose, registered_ms=2 * W, grant_sha256=grant.sha256,
        dataset_sha256=PIN, replay_sha256=PIN, policy_sha256=policy.sha256, specification_sha256=PIN,
        endpoint="mean-paired-return", deadline_ms=11 * W,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=0),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    ))
    registry.approve_freeze(Freeze(
        freeze_id="one-shot", registration_id=record.registration_id, registration_sha256=record.sha256,
        grant_sha256=grant.sha256, evaluation=period, frozen_ms=4 * W, candidate_sha256=PIN,
        evaluation_code_sha256=PIN, unseen_evidence_sha256=PIN,
        release_sha256=digest(canonical_json(("decision.json", "synthetic-frozen-release.v1"))),
    ))
    coordinator = Coordinator(registry, tmp_path, "owner-root", lambda: policy,
                              quota_bytes=1 << 30, clock=lambda: 9 * W)
    original = registry.record_release
    with monkeypatch.context() as patch:
        def interrupted(*args):
            if failure == "after_commit":
                original(*args)
            raise RuntimeError("release interruption")

        if failure:
            patch.setattr(registry, "record_release", interrupted)
            with pytest.raises(RuntimeError, match="release interruption"):
                coordinator.evaluate_frozen("one-shot", tmp_path / "release")
        else:
            assert coordinator.evaluate_frozen("one-shot", tmp_path / "release").run_id == "one-shot"
    monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("verify opened an input"))
    if failure == "before_commit":
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("frozen-study", "one-shot")
        with sqlite3.connect(registry.path) as connection:
            connection.execute("INSERT INTO released_runs VALUES (?, ?, ?, ?, ?)",
                               ("one-shot", "frozen-study", grant.requester, "release", PIN))
        with pytest.raises(ResearchError, match="release_manifest_unpinned"):
            coordinator.verify("frozen-study", "one-shot")
    else:
        manifest = coordinator.verify("frozen-study", "one-shot")
        artifacts = manifest["artifacts"]
        assert isinstance(artifacts, dict)
        assert set(artifacts) == {"decision.json"}
    with pytest.raises(ResearchError, match="grant_consumed"):
        coordinator.evaluate_frozen("one-shot", tmp_path / "second")
    assert [item.state for item in registry.access_events("one-shot")] == ["STARTED", "RECORDED", "DENIED"]
