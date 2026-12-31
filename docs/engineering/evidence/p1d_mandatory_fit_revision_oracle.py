"""Probe two label revisions through the reviewed retained reader and fold adapter."""
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from research.access import authorize
from research.contracts import (
    ActivePolicy,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
)
from research.datasets import DatasetStore, SourceRow
from research.folds import admit_retained_labels, plan_folds
from research.registry import Registry
from tests.test_p1d_folds import W, design, planning_scope, registration, span
from tests.test_p1d_snapshots import FixtureSource


def lease(source, window, operation, reference=None):
    grant = ScopeGrant(
        grant_id="labels", requester="owner", purpose="synthetic", source=source,
        operations=("snapshot", "run-development"), markets=("AAA", "BBB"), evaluation=span(0, 32),
        windows=(window,), development_end_ms=40 * W, closed_through_ms=32 * W,
        valid_until_ms=50 * W, snapshots=() if reference is None else (reference,),
    )
    record = ReadPlan(
        grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester, source=source,
        purpose=grant.purpose, markets=grant.markets, evaluation=grant.evaluation, windows=(window,),
        snapshot=reference,
    )
    return authorize(record, lambda: ActivePolicy(requester=grant.requester, grants=(grant,), protected=()),
                     operation, clock=lambda: 40 * W)


async def check(root: Path, original: str, correction: str):
    root.mkdir()
    identity = SourceIdentity(name="label-revision-witness", venue="synthetic", network="testnet", retained_root="audit")
    window = ReadWindow(family="labels", event=span(0, 32), evidence=span(0, 33))
    rows = (
        SourceRow("labels", "AAA", 3 * W, "outcome", original, 4 * W, 4 * W, 4 * W,
                  "proved-clock", (3 * W, 4 * W, "resolved", .10, None, None)),
        SourceRow("labels", "AAA", 3 * W, "outcome", correction, 4 * W + 1, 4 * W + 1, 4 * W + 1,
                  "proved-clock", (3 * W, 4 * W, "resolved", -.10, original, None)),
    )
    provider = FixtureSource(identity, rows)
    registry = Registry(root / "registry.sqlite")
    store = DatasetStore(registry, root, "audit", quota_bytes=16 << 20)
    ref = await store.extract(lease(identity, window, "snapshot"), provider, root / "retained")
    record = registration().model_copy(update={"folds": design(), "deadline_ms": 40 * W})
    scope = planning_scope()
    scope = scope.model_copy(update={"windows": (*scope.windows, window)})
    fold_plan = plan_folds(record, scope)
    with store.open_snapshot(lease(identity, window, "run-development", ref), ref) as snapshot:
        labels = tuple(snapshot.rows())
    try:
        members = list(admit_retained_labels(fold_plan, labels))
    except ResearchError as error:
        return {"original": original, "correction": correction, "retained_order": [row.record_id for row in labels],
                "outcome": error.reason}
    return {
        "original": original, "correction": correction, "retained_order": [row.record_id for row in labels],
        "early_admitted": [row.label.label_id for row in members if row.fold_id == "one" and row.reason is None],
        "later_admitted": [row.label.label_id for row in members if row.fold_id == "two" and row.reason is None],
    }


async def main():
    with TemporaryDirectory(prefix="p1d-fit-label-revision-") as work:
        root = Path(work)
        backward = await check(root / "backward", "z-original", "a-amendment")
        forward = await check(root / "forward", "a-original", "z-amendment")
    print(json.dumps({"application": sys.argv[1], "backward": backward, "forward": forward}, indent=2))
    assert backward["early_admitted"] == ["z-original"]
    assert backward["later_admitted"] == ["a-amendment"]
    assert forward["early_admitted"] == ["a-original"]
    assert forward["later_admitted"] == ["z-amendment"]


if __name__ == "__main__":
    asyncio.run(main())
