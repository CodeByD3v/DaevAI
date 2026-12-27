"""Independent byte and permission assertions for retained synthetic data."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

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
from research.registry import Registry

W = BAR_MS


class FixtureSource:
    def __init__(self, identity: SourceIdentity, rows: tuple[SourceRow, ...]) -> None:
        self.identity = identity
        self.fixture = rows
        self.opens = 0

    @asynccontextmanager
    async def open(self, _lease):
        self.opens += 1
        yield self

    async def rows(self, window: ReadWindow):
        for row in self.fixture:
            if row.family == window.family:
                yield row


def trade(close: int = 101, opened: int = 0) -> SourceRow:
    return SourceRow("trade", "AAA", opened, "candle", f"c{opened}", opened + W, opened + W, opened + W,
                     "visible", (100, 103, 99, close, 2, 200, None, None, 1, "COMPLETE", 1, 1,
                                 "fixture", False, None, None))


def lease(operation: Operation = "snapshot", reference: SnapshotRef | None = None, who: str = "owner") -> ReadLease:
    source = SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="research-root")
    scope = Span(start=0, end=2 * W)
    window = ReadWindow(family="trade", event=scope, evidence=Span(start=0, end=3 * W))
    grant = ScopeGrant(
        grant_id=f"{who}-grant", requester=who, purpose="synthetic", source=source,
        operations=("snapshot", "run-development"), markets=("AAA",), evaluation=scope,
        windows=(window,), closed_through_ms=2 * W, development_end_ms=3 * W,
        valid_until_ms=10 * W, snapshots=() if reference is None else (reference,),
    )
    policy = ActivePolicy(requester=who, grants=(grant,), protected=())
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=who,
                    source=source, purpose=grant.purpose, markets=grant.markets, evaluation=scope,
                    windows=(window,), snapshot=reference)
    return authorize(plan, lambda: policy, operation, clock=lambda: 3 * W)


@pytest.mark.asyncio
async def test_same_content_retains_distinct_acquisitions_and_detects_corruption(tmp_path: Path) -> None:
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    first = await store.extract(grant, source, tmp_path / "first")
    second = await store.extract(grant, source, tmp_path / "second")
    repaired_source = FixtureSource(grant.grant.source, (trade(102),))
    repaired = await store.extract(grant, repaired_source, tmp_path / "repaired")
    assert first.content_id == second.content_id != repaired.content_id
    assert first.acquisition_id != second.acquisition_id
    assert first.manifest_sha256 != second.manifest_sha256
    assert source.opens == 2
    with store.open_snapshot(lease("run-development", first), first) as verified:
        assert [item.payload[3] for item in verified.rows()] == [101]

    with pytest.raises(ResearchError, match="scope_denied"):
        store.open_snapshot(lease("run-development", second, "other"), first)
    shard, = (tmp_path / "first" / first.acquisition_id).glob("*.jsonl")
    raw = shard.read_bytes()
    assert raw == (b'{"v":[0,0,0,"c0",14400000,14400000,14400000,"visible",'
                   b'100,103,99,101,2,200,null,null,1,"COMPLETE",1,1,"fixture",false,null,null]}\n')
    shard.write_bytes(raw.replace(b"101", b"102", 1))
    with pytest.raises(ResearchError, match="snapshot_integrity"):
        store.open_snapshot(lease("run-development", first), first)


@pytest.mark.asyncio
async def test_repeated_coverage_audits_bind_the_same_snapshot_after_restart(tmp_path: Path) -> None:
    location = tmp_path / "index.sqlite"
    store = DatasetStore(Registry(location), tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    first = await store.extract(grant, source, tmp_path / "first")
    replay = lease("run-development", first)
    with store.open_snapshot(replay, first) as verified:
        embedded = verified.coverage()
    before = store.audit(replay, first)
    restarted = DatasetStore(Registry(location), tmp_path, "research-root", quota_bytes=1 << 31)
    after = restarted.audit(replay, first)
    audit_id = before["audit_id"]
    coverage = before["coverage"]
    assert isinstance(audit_id, str)
    assert isinstance(coverage, dict) and isinstance(embedded, dict)
    assert audit_id != after["audit_id"] != embedded["audit_id"]
    assert before["snapshot"] == after["snapshot"] == first.model_dump(mode="json")
    assert before["coverage"] == after["coverage"]
    assert coverage["candle_coverage"] == embedded["candle_coverage"]
    assert restarted.read_audit(replay, first, audit_id) == before
    assert restarted.read_audit(replay, first, embedded["audit_id"]) == embedded
    with pytest.raises(ResearchError, match="scope_denied"):
        restarted.read_audit(lease("run-development"), first, audit_id)
    repaired = await restarted.extract(lease("snapshot", first),
                                      FixtureSource(grant.grant.source, (trade(102), trade(opened=W))),
                                      tmp_path / "repaired", parent=first)
    with restarted.open_snapshot(lease("run-development", repaired), repaired) as verified:
        assert verified.manifest.parent == first
    with restarted.open_snapshot(replay, first) as verified:
        assert verified.coverage() == embedded
    assert source.opens == 1


@pytest.mark.asyncio
async def test_out_of_window_source_row_aborts_without_publication(tmp_path: Path) -> None:
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(opened=2 * W),))
    with pytest.raises(ResearchError, match="source_outside_read_window"):
        await store.extract(grant, source, tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


@pytest.mark.asyncio
async def test_wrong_source_is_rejected_before_open(tmp_path: Path) -> None:
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    source = FixtureSource(grant.grant.source.model_copy(update={"network": "other"}), (trade(),))
    with pytest.raises(ResearchError, match="source_binding_mismatch"):
        await store.extract(grant, source, tmp_path / "rejected")
    assert source.opens == 0


@pytest.mark.asyncio
async def test_concurrent_publishers_cannot_open_the_same_destination(tmp_path: Path) -> None:
    path = tmp_path / "index.sqlite"
    first = DatasetStore(Registry(path), tmp_path, "research-root", quota_bytes=1 << 31)
    second = DatasetStore(Registry(path), tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    started, resume = asyncio.Event(), asyncio.Event()

    class PausedSource(FixtureSource):
        @asynccontextmanager
        async def open(self, approved):
            async with super().open(approved) as session:
                started.set()
                await resume.wait()
                yield session

    source = PausedSource(grant.grant.source, (trade(),))
    competitor = FixtureSource(grant.grant.source, (trade(102),))
    destination = tmp_path / "same"
    running = asyncio.create_task(first.extract(grant, source, destination))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        with pytest.raises(ResearchError, match="acquisition_in_progress"):
            await second.extract(grant, competitor, destination)
        assert competitor.opens == 0 and not destination.exists()
    finally:
        resume.set()
        reference = await asyncio.wait_for(running, timeout=5)
    with second.open_snapshot(lease("run-development", reference), reference) as verified:
        assert [item.payload[3] for item in verified.rows()] == [101]
    with pytest.raises(ResearchError, match="destination_reserved"):
        await second.extract(grant, competitor, destination)
    assert competitor.opens == 0


@pytest.mark.asyncio
async def test_recover_prepared_publication_without_a_second_source_read(tmp_path: Path, monkeypatch) -> None:
    registry = Registry(tmp_path / "index.sqlite")
    store = DatasetStore(registry, tmp_path, "research-root", quota_bytes=1 << 31)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    original = registry.publish_acquisition
    pinned: list[SnapshotRef] = []

    def interrupt(_lease: ReadLease, reference: SnapshotRef) -> None:
        pinned.append(reference)
        raise ResearchError("fixture_interruption")

    monkeypatch.setattr(registry, "publish_acquisition", interrupt)
    with pytest.raises(ResearchError, match="fixture_interruption"):
        await store.extract(grant, source, tmp_path / "interrupted")
    reference, = pinned
    with pytest.raises(ResearchError, match="snapshot_integrity"):
        store.open_snapshot(lease("run-development", reference), reference)
    monkeypatch.setattr(registry, "publish_acquisition", original)
    assert store.recover_development(grant, reference) == reference
    assert store.recover_development(grant, reference) == reference
    assert source.opens == 1
