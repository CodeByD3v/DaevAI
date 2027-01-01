"""Independently mutate retained synthetic input families and reject socket scope."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from sqlalchemy.engine import make_url

from docs.engineering.evidence.p1d_final_oracles import cross_process
from research.access import ReadLease, authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    DatabaseIdentity,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
    Span,
)
from research.datasets import DatasetStore, SourceRow
from research.postgres import PostgresSource
from research.registry import Registry
from tests.test_p1d_snapshots import FixtureSource, lease, trade

W = BAR_MS


async def reject_socket() -> str:
    event = Span(start=0, end=2 * W)
    identity = SourceIdentity(name="fixture", venue="synthetic", network="testnet", database=DatabaseIdentity(
        database="disposable", host="127.0.0.1", port=5432,
    ))
    window = ReadWindow(family="trade", event=event, evidence=event)
    grant = ScopeGrant(grant_id="socket-fixture", requester="tester", purpose="synthetic", source=identity,
                       operations=("snapshot",), markets=("AAA",), evaluation=event, windows=(window,),
                       closed_through_ms=event.end, development_end_ms=event.end, valid_until_ms=4 * W)
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester, source=identity,
                    purpose=grant.purpose, markets=grant.markets, evaluation=event, windows=(window,))
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
    scope = authorize(plan, lambda: policy, "snapshot", clock=lambda: W)
    engine = Mock(url=make_url("postgresql+asyncpg:///disposable?host=/var/run/postgresql"))
    try:
        async with PostgresSource(engine, identity, source_revision="fixture").open(scope):
            raise AssertionError("socket opened")
    except ResearchError as error:
        assert error.reason == "source_binding_mismatch"
        engine.connect.assert_not_called()
        return error.reason


def corruption_matrix(store: DatasetStore, lease: ReadLease, reference: SnapshotRef, bundle: Path) -> dict[str, object]:
    """No consumer receives a verified snapshot after any substituted retained byte."""
    with store.open_snapshot(lease, reference) as snapshot:
        shards = {entry.window.family: bundle / entry.name for entry in snapshot.manifest.shards}
    rows = {family: path.read_bytes() for family, path in shards.items()}
    assert len(shards) == 7

    def refuses() -> None:
        try:
            with store.open_snapshot(lease, reference):
                raise AssertionError("changed snapshot admitted to consumers")
        except ResearchError as error:
            assert error.reason == "snapshot_integrity", error.reason

    substitutions = 0
    for index, (family, path) in enumerate(shards.items()):
        body = rows[family]
        neighbour = tuple(rows.values())[(index + 1) % len(rows)]
        for invalid in (None, body[:-1], b"!" + body[1:], neighbour):
            path.unlink()
            if invalid is not None:
                path.write_bytes(invalid)
            refuses()
            if invalid is not None:
                path.unlink()
            path.write_bytes(body)
            substitutions += 1

    manifest_path = bundle / "snapshot-manifest.json"
    manifest = manifest_path.read_bytes()
    changed = json.loads(manifest)
    changed["shards"][0]["rows"] += 1
    manifest_path.write_bytes(json.dumps(changed, sort_keys=True, separators=(",", ":")).encode())
    refuses()
    manifest_path.write_bytes(manifest)

    trade_path = shards["trade"]
    external = bundle.parent / "identical-outside-shard.jsonl"
    external.write_bytes(rows["trade"])
    trade_path.unlink()
    symlink = "unavailable"
    try:
        trade_path.symlink_to(external)
        refuses()
        symlink = "denied"
    except (OSError, NotImplementedError):
        pass
    finally:
        if trade_path.is_symlink():
            trade_path.unlink()
        trade_path.write_bytes(rows["trade"])
    with store.open_snapshot(lease, reference) as snapshot:
        assert len(tuple(snapshot.rows())) == len(rows)
    return {"families": sorted(shards), "shard_failures_before_consumption": substitutions,
            "descriptor_count": "denied", "same_bytes_outside_symlink": symlink, "original_reopened": True}


async def retained_mutations() -> dict[str, object]:
    event = Span(start=0, end=2 * W)
    evidence = Span(start=0, end=3 * W)
    before = (
        trade(),
        SourceRow("mark", "AAA", 0, "candle", "mark", W, W, W, "clock", (100, 103, 99, 101, "native", None, None)),
        SourceRow("funding", "AAA", W, "regular", "fund", W, W, W, "clock",
                  (.01, 100, "reported", "regular_settlement", None, W, None, None)),
        SourceRow("lifetime", "AAA", 0, "listing", "life", 0, 0, 0, "clock", (0, 2 * W, "a", "fixture", None, None)),
        SourceRow("quality", "AAA", 0, "quality", "quality", W, W, W, "clock", (0, "UNKNOWN", "fixture", None, None)),
        SourceRow("metadata", "AAA", 0, "instrument", "meta", 0, 0, 0, "clock", ("a", "b", "c", None, None)),
        SourceRow("labels", "AAA", 0, "outcome", "label", W, W, W, "clock", (0, W, "resolved", .01, None, None)),
    )
    changed = (
        ("trade", 0, trade(102)),
        ("mark", 1, replace(before[1], payload=(100, 103, 99, 102, "native", None, None))),
        ("funding", 2, replace(before[2], payload=(.02, *before[2].payload[1:]))),
        ("lifetime", 3, replace(before[3], payload=(0, 2 * W, "b", "fixture", None, None))),
        ("quality", 4, replace(before[4], payload=(0, "INCOMPLETE", "fixture", None, None))),
        ("metadata", 5, replace(before[5], payload=("d", "b", "c", None, None))),
        ("labels", 6, replace(before[6], payload=(0, W, "resolved", .02, None, None))),
        ("availability", 0, replace(before[0], available_ms=W + 1)),
    )
    with TemporaryDirectory(prefix="w10-stat-input-mutation-") as directory:
        root = Path(directory)
        windows = tuple(ReadWindow(family=row.family, event=event, evidence=evidence) for row in before)
        binding = lease(windows=windows)
        store = DatasetStore(Registry(root / "registry.sqlite"), root, "research-root", quota_bytes=32 << 20)

        async def acquire(name: str, rows: tuple[SourceRow, ...]) -> SnapshotRef:
            return await store.extract(binding, FixtureSource(binding.plan.source, rows), root / name)

        original = await acquire("original", before)
        identical = await acquire("identical", before)
        assert original.content_id == identical.content_id and original.manifest_sha256 != identical.manifest_sha256
        fingerprints = {}
        for name, i, row in changed:
            acquired = await acquire(name, (*before[:i], row, *before[i + 1:]))
            fingerprints[name] = acquired.content_id
            assert acquired.content_id != original.content_id
            reread = lease("run-development", acquired, windows=windows)
            with store.open_snapshot(reread, acquired) as snapshot:
                retained = tuple(snapshot.rows())
                assert len(retained) == len(before)
                assert set(retained) == {*before[:i], row, *before[i + 1:]}
        assert len(set(fingerprints.values())) == len(changed)
        original_lease = lease("run-development", original, windows=windows)
        return {"original_content": original.content_id, "individual_mutations": fingerprints,
                "corruption": corruption_matrix(store, original_lease, original, root / "original" / original.acquisition_id)}


async def run() -> dict[str, object]:
    return {"socket": await reject_socket(), "inputs": await retained_mutations()}


if __name__ == "__main__":
    result = asyncio.run(run())
    result["offline_replay"] = cross_process()
    print(json.dumps(result, indent=2))
