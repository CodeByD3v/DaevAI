# P1-D retained scope and acquisition verification

The executable probe below was run on Windows with CPython 3.11.9 from the repository
root at `6f6ddb3382c7a1a9fa977560910eefdfc6cafc71`. Copy the code block to a
temporary Python file and run it with the repository on `PYTHONPATH`. It uses
two invented trade candles in a temporary local SQLite registry and filesystem bundle.

The two physical bundles totaled 4,802 bytes and had equal normalized content ID
`a7ecbe91f757cbf4f37d3419e90d47be05fa03f01373cd92b30e79005115f855`, distinct
grants and acquisition/manifest IDs, and separate audit IDs. The narrow lease
was denied before any snapshot path validation, an equal-content acquisition
could not authorize the other acquisition or its audit, and the quota independently
charged both bundles. The successful result is synthetic scope evidence.

```python
"""Synthetic check of retained acquisition scope, aliases, and quota."""

import asyncio
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research.access import authorize
from research.contracts import ActivePolicy, ReadWindow, ResearchError, Span
from research.datasets import DatasetStore
from research.registry import Registry
from tests.test_p1d_snapshots import FixtureSource, W, lease, trade


def reason(expected, fn):
    try:
        fn()
    except ResearchError as exc:
        assert exc.reason == expected, exc.reason
    else:
        raise AssertionError(f"expected {expected}")


async def main(root):
    registry = Registry(root / "audit.sqlite")
    now = [3 * W]
    store = DatasetStore(registry, root, "research-root", quota_bytes=1 << 31, clock=lambda: now[0])
    authorization = lease()
    provider = FixtureSource(authorization.grant.source, (trade(), trade(opened=W)))
    first = await store.extract(authorization, provider, root / "first")
    now[0] += 22
    second_authorization = lease(who="separate-enrollment")
    second = await store.extract(second_authorization, provider, root / "second")
    assert first.content_id == second.content_id
    assert first.acquisition_id != second.acquisition_id
    assert first.manifest_sha256 != second.manifest_sha256

    first_replay = lease("run-development", first)
    second_replay = lease("run-development", second, who="separate-enrollment")
    with store.open_snapshot(first_replay, first) as original:
        assert original.manifest.started_ms == 3 * W
        initial_audit = original.manifest.audit_id
    with store.open_snapshot(second_replay, second) as duplicate:
        assert duplicate.manifest.started_ms == 3 * W + 22
        assert duplicate.manifest.audit_id != initial_audit
    assert store.audit(first_replay, first)["audit_id"] != initial_audit

    scope = Span(start=0, end=W)
    cutoff = W + W // 2
    window = ReadWindow(family="trade", event=scope, evidence=Span(start=0, end=cutoff))
    grant = first_replay.grant.model_copy(update={"evaluation": scope, "windows": (window,),
                                                  "development_end_ms": cutoff, "closed_through_ms": cutoff})
    plan = first_replay.plan.model_copy(update={"grant_sha256": grant.sha256, "windows": (window,),
                                                "evaluation": scope})
    policy = ActivePolicy(requester=grant.requester, grants=(grant,),
                          protected=(Span(start=cutoff, end=6 * W),))
    narrow = authorize(plan, lambda: policy, "run-development", clock=lambda: 3 * W)
    with patch("research.datasets._safe_stat", side_effect=AssertionError("unexpected retained path read")):
        reason("scope_denied", lambda: store.open_snapshot(narrow, first))
        reason("scope_denied", lambda: store.open_snapshot(second_replay, first))
        reason("scope_denied", lambda: store.read_audit(second_replay, first, initial_audit))

    physical_bytes = sum(file.stat().st_size for folder in ("first", "second")
                         for file in (root / folder).rglob("*") if file.is_file())
    quota = DatasetStore(registry, root, "research-root", quota_bytes=physical_bytes + 1)
    try:
        await quota.extract(authorization, provider, root / "third")
    except ResearchError as exc:
        assert exc.reason in ("snapshot_quota", "snapshot_size_limit"), exc.reason
        assert not (root / "third").exists()
    else:
        raise AssertionError("equal-content acquisition escaped independent quota")

    return {"equal_content_id": first.content_id, "independent_grants": True,
            "independent_audit_ids": True, "denied_before_retained_path": True,
            "two_bundle_bytes": physical_bytes, "third_rejected_under_quota": True}


with TemporaryDirectory(prefix="p1d-independent-scope-") as directory:
    report = asyncio.run(main(Path(directory)))
report["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
print(json.dumps(report, indent=2))
```
