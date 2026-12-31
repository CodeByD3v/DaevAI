"""Exercise local scoped entry-point denials without opening protected payloads."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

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


async def check(root: Path) -> dict[str, Any]:
    source = SourceIdentity(name="scope-proof", venue="synthetic", network="testnet", retained_root="scope")
    seeded = SnapshotRef(acquisition_id="enrolled-metadata-only", content_id=PIN, manifest_sha256=PIN)
    grant = ScopeGrant(
        grant_id="enrolled", requester="fixture-owner", purpose="synthetic", source=source,
        operations=("snapshot", "plan", "run-development", "verify"), markets=("AAA",), evaluation=span(0, 35),
        windows=(
            ReadWindow(family="trade", event=span(0, 35), evidence=span(0, 39)),
            ReadWindow(family="mark", event=span(0, 35), evidence=span(0, 39)),
            ReadWindow(family="funding", event=span(0, 37), evidence=span(0, 39)),
        ),
        snapshots=(seeded,), closed_through_ms=35 * W, development_end_ms=39 * W,
        valid_until_ms=50 * W,
    )
    current = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    clock = [38 * W]
    registry = Registry(root / "ledger.sqlite", clock=lambda: clock[0])
    coordinator = Coordinator(registry, root, "scope", lambda: current[0], quota_bytes=1 << 27,
                              clock=lambda: clock[0])
    design = StudyDesign(runtime_sha256=runtime_identity(), adjudication_ms=37 * W,
                         profile_id="authorization-fixture", timing_evidence_ref="synthetic-clock",
                         required_features=("close_return_1.v1",),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                 alpha=.05, seed=23, plausibility_sha256=PIN),
                         minimum_effect=.01, target_power=.8, max_report_bytes=1 << 20)
    folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 4), validation=span(6, 12)),
        Fold(fold_id="b", train=span(0, 12), validation=span(14, 20)),
        Fold(fold_id="c", train=span(0, 20), validation=span(22, 28)),
    ))

    def enroll(registration_id: str, policy: ActivePolicy) -> None:
        registry.register(Registration(
            registration_id=registration_id, owner_approval="fixture-owner", independent_reviewer="fixture-reviewed",
            hypothesis="scope fixture", registered_ms=0, purpose="synthetic", grant_sha256=grant.sha256,
            dataset_sha256=seeded.manifest_sha256, replay_sha256=design.sha256, policy_sha256=policy.sha256,
            specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=55 * W, folds=folds,
            candidate_budget=Budget(configurations=1, fits=0, evaluations=27),
            control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
        ))
        registry.enroll_design(registration_id, design.canonical_bytes)

    original = current[0]
    protected = original.model_copy(update={"protected": (span(12, 14),)})
    revoked = original.model_copy(update={"revoked": (grant.grant_id,)})
    changed_grant = grant.model_copy(update={"source": source.model_copy(update={"name": "other"})})
    substituted = original.model_copy(update={"grants": (changed_grant,)})
    for id_, policy in (("original", original), ("protected", protected), ("revoked", revoked), ("substituted", substituted)):
        enroll(id_, policy)
    assert len(coordinator.plan("original").folds) == 3

    calls: list[str] = []
    outcomes: dict[str, dict[str, str]] = {}

    def reject_payload(*args, **kwargs):
        calls.append("payload")
        raise AssertionError("denied request reached payload activity")

    with MonkeyPatch.context() as patch:
        patch.setattr(coordinator, "_source", reject_payload)
        patch.setattr(coordinator.store, "open_snapshot", reject_payload)
        patch.setattr(registry, "released_run", reject_payload)
        for state, policy, time, expected in (
            ("expired", original, grant.valid_until_ms, "scope_denied"),
            ("revoked", revoked, 38 * W, "scope_denied"),
            ("substituted", substituted, 38 * W, "scope_denied"),
            ("protected", protected, 38 * W, "protected_overlap"),
        ):
            current[0], clock[0] = policy, time
            registration = "original" if state == "expired" else state
            outcomes[state] = {}
            for operation in ("plan", "snapshot", "run-development", "verify"):
                try:
                    if operation == "plan":
                        coordinator.plan(registration)
                    elif operation == "snapshot":
                        await coordinator.snapshot(grant.grant_id if state != "substituted" else "unknown",
                                                   root / f"output-{state}")
                    elif operation == "run-development":
                        coordinator.run_development(registration, "unused", seeded.acquisition_id, root / f"run-{state}")
                    else:
                        coordinator.verify(registration, "unused")
                except ResearchError as error:
                    assert error.reason == expected, (state, operation, error.reason)
                    outcomes[state][operation] = error.reason
                else:
                    raise AssertionError(f"{operation} accepted {state}")
            assert not registry.trials(registration)
    assert not calls and not list(root.glob("run-*")) and not list(root.glob("output-*"))
    return {"actual_coordinator": outcomes, "payload_calls": len(calls), "real_inputs": 0,
            "substituted_snapshot_case": "unknown_grant_id"}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-scope-proof-") as temporary:
        print(json.dumps(asyncio.run(check(Path(temporary))), indent=2))
