"""Reject an off-grid native mark at the actual acquisition boundary."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence import p1d_mandatory_cohort_probe as fixture
from research.contracts import (
    ActivePolicy,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
)
from research.registry import Registry
from research.runner import Coordinator
from tests.test_p1d_snapshots import FixtureSource

H = fixture.W


async def verify(root):
    source_id = SourceIdentity(name="mark-clock", venue="synthetic", network="testnet", retained_root="mark")
    evaluation = fixture.span(0, 3)
    window = ReadWindow(family="mark", event=evaluation, evidence=fixture.span(0, 5))
    grant = ScopeGrant(grant_id="scope", requester="test-reviewer", purpose="synthetic", source=source_id,
                       operations=("snapshot",), markets=("AAA",), evaluation=evaluation, windows=(window,),
                       development_end_ms=5 * H, closed_through_ms=3 * H, valid_until_ms=6 * H)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
    inputs = await fixture.source_rows(grant, damage=False)
    rows = tuple(replace(row, event_ms=H + 1) if row.event_ms == H else row
                 for row in inputs if row.family == "mark")
    source = FixtureSource(source_id, rows)
    registry = Registry(root / "registry.sqlite", clock=lambda: 4 * H)
    coord = Coordinator(registry, root, "mark", lambda: policy, quota_bytes=1 << 25,
                        clock=lambda: 4 * H, sources={source_id: source})
    destination = root / "invalid-mark"
    try:
        await coord.snapshot(grant.grant_id, destination)
    except ResearchError as error:
        assert error.reason == "source_outside_read_window", error.reason
        reason = error.reason
    else:
        raise AssertionError("Off-grid mark was admitted")
    assert source.opens == 1
    assert not (destination / "manifest.json").exists()
    return {"event_ms": H + 1, "reason": reason, "source_opens": source.opens, "manifest_released": False}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-clock-fault-audit-") as tmp:
        print(json.dumps(asyncio.run(verify(Path(tmp))), indent=2))
