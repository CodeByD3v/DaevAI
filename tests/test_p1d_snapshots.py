"""Independent byte and permission assertions for retained synthetic data."""

import asyncio
import os
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from pathlib import Path

import pytest

from backtest.models import BacktestConfig
from features.contracts import MarketKey, StreamKey
from features.contracts import ReadWindow as FeatureWindow
from features.registry import FeatureProfile
from research.access import ReadLease, authorize
from research.availability import AvailabilityIndex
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
from research.replay import execution_projection, snapshot_decisions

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


def lease(operation: Operation = "snapshot", reference: SnapshotRef | None = None, who: str = "owner", *,
          windows: tuple[ReadWindow, ...] | None = None) -> ReadLease:
    source = SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="research-root")
    scope = Span(start=0, end=2 * W)
    windows = windows or (ReadWindow(family="trade", event=scope, evidence=Span(start=0, end=3 * W)),)
    grant = ScopeGrant(
        grant_id=f"{who}-grant", requester=who, purpose="synthetic", source=source,
        operations=("snapshot", "run-development"), markets=("AAA",), evaluation=scope,
        windows=windows, closed_through_ms=2 * W, development_end_ms=3 * W,
        valid_until_ms=10 * W, snapshots=() if reference is None else (reference,),
    )
    policy = ActivePolicy(requester=who, grants=(grant,), protected=())
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=who,
                    source=source, purpose=grant.purpose, markets=grant.markets, evaluation=scope,
                    windows=windows, snapshot=reference)
    return authorize(plan, lambda: policy, operation, clock=lambda: 3 * W)


@pytest.mark.asyncio
async def test_diagnostic_budget_failure_refuses_before_source_access(tmp_path: Path) -> None:
    approved = lease()
    source = FixtureSource(approved.plan.source, (trade(),))
    registry = Registry(tmp_path / "index.sqlite")
    store = DatasetStore(registry, tmp_path, "research-root", quota_bytes=1)
    with pytest.raises(ResearchError, match="snapshot_quota"):
        await store.extract(approved, source, tmp_path / "tiny")
    assert source.opens == 0 and not (tmp_path / "tiny").exists()


@pytest.mark.asyncio
async def test_stalled_provider_is_cancelled_before_snapshot_publication(tmp_path: Path, monkeypatch) -> None:
    class Stalled(FixtureSource):
        closed = False

        @asynccontextmanager
        async def open(self, approved):
            try:
                yield self
            finally:
                self.closed = True

        async def rows(self, window):
            await asyncio.Future()
            yield trade()

    approved = lease()
    source = Stalled(approved.grant.source, ())
    store = DatasetStore(Registry(tmp_path / "ledger.sqlite"), tmp_path, "research-root", quota_bytes=8 << 20)
    monkeypatch.setattr("research.datasets._EXPORT_SECONDS", .02)
    with pytest.raises(ResearchError, match="snapshot_timeout"):
        await store.extract(approved, source, tmp_path / "stalled")
    assert source.closed and not (tmp_path / "stalled").exists()
    assert not tuple(tmp_path.glob(".staged-*"))
    await store.extract(approved, FixtureSource(approved.grant.source, (trade(),)), tmp_path / "recovery")


@pytest.mark.asyncio
@pytest.mark.parametrize("limit_kind", ("rows", "bytes"))
async def test_duplicate_input_exhausts_processing_before_retention(tmp_path: Path, monkeypatch, limit_kind) -> None:
    approved = lease()
    registry = Registry(tmp_path / "registry.sqlite")
    store = DatasetStore(registry, tmp_path, "research-root", quota_bytes=8 << 20)
    row = trade()
    if limit_kind == "rows":
        monkeypatch.setattr("research.datasets.MAX_RECORDS", 2)
    else:
        monkeypatch.setattr("research.datasets._DECODED_BYTES", 2 * len(row.encode(0)))
    unique = await store.extract(approved, FixtureSource(approved.plan.source, (row,)), tmp_path / "unique")
    exact = await store.extract(approved, FixtureSource(approved.plan.source, (row,) * 2), tmp_path / "exact")
    assert exact.content_id == unique.content_id
    with pytest.raises(ResearchError, match=f"^decoded_{limit_kind}_limit$"):
        await store.extract(approved, FixtureSource(approved.plan.source, (row,) * 3), tmp_path / "overflow")
    assert not (tmp_path / "overflow").exists() and not list(tmp_path.glob(".staged-*"))
    counts = registry.acquisition_input_accounting(exact.acquisition_id).families["trade"]
    assert counts.received_records == counts.validated_records == 2
    assert counts.duplicate_records == counts.retained_records == 1
    assert counts.decoded_bytes == 2 * counts.retained_bytes


@pytest.mark.asyncio
async def test_window_and_family_changes_do_not_reset_decoded_limit(tmp_path: Path, monkeypatch) -> None:
    row = trade()
    mark = replace(row, family="mark", payload=(100, 103, 99, 101, "native", None, None))
    scope = Span(start=0, end=2 * W)
    wide = Span(start=0, end=3 * W)
    tight = Span(start=0, end=2 * W)
    approved = lease(windows=(
        ReadWindow(family="trade", event=scope, evidence=wide),
        ReadWindow(family="trade", event=scope, evidence=tight),
        ReadWindow(family="mark", event=scope, evidence=wide),
    ))
    registry = Registry(tmp_path / "registry.sqlite")
    store = DatasetStore(registry, tmp_path, "research-root", quota_bytes=8 << 20)
    monkeypatch.setattr("research.datasets.MAX_RECORDS", 2)
    with pytest.raises(ResearchError, match="^decoded_rows_limit$"):
        await store.extract(approved, FixtureSource(approved.plan.source, (row, mark)), tmp_path / "overflow")
    assert not (tmp_path / "overflow").exists() and not tuple(tmp_path.glob(".staged-*"))


@pytest.mark.asyncio
async def test_availability_index_read_cap_cleans_index_scratch(tmp_path: Path, monkeypatch) -> None:
    approved = lease()
    registry = Registry(tmp_path / "registry.sqlite")
    store = DatasetStore(registry, tmp_path, "research-root", quota_bytes=8 << 20)
    reference = await store.extract(
        approved, FixtureSource(approved.plan.source, (trade(), trade(opened=W))), tmp_path / "retained",
    )
    monkeypatch.setattr("research.availability.MAX_RECORDS", 1)
    with store.open_snapshot(lease("run-development", reference), reference) as snapshot:
        with pytest.raises(ResearchError, match="^availability_index_limit$"):
            AvailabilityIndex(snapshot, tmp_path)
        assert not tuple(tmp_path.glob("availability-*"))
        assert len(list(snapshot.rows())) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", (0, -1))
async def test_availability_index_rejects_offset_substitution(tmp_path: Path, offset: int) -> None:
    approved = lease()
    store = DatasetStore(Registry(tmp_path / "registry.sqlite"), tmp_path, "research-root", quota_bytes=8 << 20)
    reference = await store.extract(
        approved, FixtureSource(approved.plan.source, (trade(), trade(opened=W))), tmp_path / "retained",
    )
    with (store.open_snapshot(lease("run-development", reference), reference) as snapshot,
          AvailabilityIndex(snapshot, tmp_path) as index):
        window = FeatureWindow(StreamKey(MarketKey("AAA", "4h"), "candle"), W, 2 * W)
        assert len(tuple(index.rows(window, "a" * 64))) == 1
        index._db.execute("UPDATE positions SET offset=? WHERE event=?", (offset, W))
        with pytest.raises(ResearchError, match="^invalid_availability_index$"):
            next(index.rows(window, "a" * 64))


@pytest.mark.asyncio
async def test_revocation_stops_reads_already_open_in_same_shard(tmp_path: Path) -> None:
    approved = lease()
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=8 << 20)
    reference = await store.extract(
        approved, FixtureSource(approved.plan.source, (trade(), trade(opened=W))), tmp_path / "retained",
    )
    replay = lease("run-development", reference)
    original = ActivePolicy(requester=replay.grant.requester, grants=(replay.grant,), protected=())
    active = [original]
    replay = authorize(replay.plan, lambda: active[0], "run-development", clock=lambda: 3 * W)
    with (store.open_snapshot(replay, reference) as snapshot, AvailabilityIndex(snapshot, tmp_path) as index,
          closing(snapshot.rows()) as rows, closing(snapshot.references(frozenset(("trade",)))) as references):
        window = FeatureWindow(StreamKey(MarketKey("AAA", "4h"), "candle"), 0, 2 * W)
        with closing(index.rows(window, "a" * 64)) as indexed:
            assert next(rows).event_ms == next(references)[2].event_ms == 0
            assert next(indexed).bar.open_time_ms == 0
            active[0] = original.model_copy(update={"revoked": (replay.grant.grant_id,)})
            for iterator in (rows, references, indexed):
                with pytest.raises(ResearchError, match="scope_denied"):
                    next(iterator)


@pytest.mark.asyncio
async def test_checked_snapshot_rejects_same_byte_file_replaced_at_open(tmp_path: Path, monkeypatch) -> None:
    approved = lease()
    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=8 << 20)
    reference = await store.extract(
        approved, FixtureSource(approved.plan.source, (trade(),)), tmp_path / "retained",
    )
    acquisition = tmp_path / "retained" / reference.acquisition_id
    shard, = acquisition.glob("*.jsonl")
    equivalent = tmp_path / "same-bytes"
    equivalent.write_bytes(shard.read_bytes())
    original_open = os.open

    def replacing_open(path, *args, **kwargs):
        if path == shard:
            shard.rename(tmp_path / "previous-shard")
            equivalent.rename(shard)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", replacing_open)
    with pytest.raises(ResearchError, match="snapshot_integrity"):
        store.open_snapshot(lease("run-development", reference), reference)


@pytest.mark.asyncio
async def test_cross_segment_candle_has_one_execution_version_and_coherent_coverage(tmp_path: Path) -> None:
    events = Span(start=0, end=2 * W)
    windows = (ReadWindow(family="lifetime", event=Span(start=0, end=1), evidence=events),
               ReadWindow(family="trade", event=events, evidence=Span(start=0, end=2 * W + 1)),
               ReadWindow(family="trade", event=events, evidence=Span(start=2 * W + 1, end=3 * W)))
    grant = lease(windows=windows)
    parent, following = trade(), trade(opened=W)
    amended = replace(trade(102), record_id="amended", observed_ms=2 * W + 1, received_ms=2 * W + 1,
                      available_ms=2 * W + 1, payload=(*trade(102).payload[:-2], parent.record_id, None))
    proof = SourceRow("lifetime", "AAA", 0, "listing", "listing", 0, 0, 0, "fixture",
                      (0, 2 * W, "g", "fixture", None, None))

    class SplitSource(FixtureSource):
        async def rows(self, window: ReadWindow):
            for row in sorted(self.fixture, key=SourceRow.sort_prefix):
                if (row.family == window.family and row.received_ms is not None
                        and window.evidence.start <= row.received_ms < window.evidence.end):
                    yield row

    store = DatasetStore(Registry(tmp_path / "index.sqlite"), tmp_path, "research-root", quota_bytes=1 << 30,
                         clock=lambda: 3 * W)
    # The provider enumerates windows in canonical order regardless of input enumeration.
    reference = await store.extract(grant, SplitSource(grant.grant.source, (amended, following, proof, parent)),
                                    tmp_path / "merged")
    replay_lease = lease("run-development", reference, windows=tuple(reversed(windows)))
    with store.open_snapshot(replay_lease, reference) as snapshot:
        config = BacktestConfig(timeframe="4h", liquidation_source="trade")
        earlier = execution_projection(snapshot.rows(), ("AAA",), events, config,
                                       adjudication_ms=2 * W, warmup_start_ms=0)
        later = execution_projection(snapshot.rows(), ("AAA",), events, config,
                                     adjudication_ms=2 * W + 1, warmup_start_ms=0)
        assert [bar.close for bar in earlier.trade["AAA"]] == [101, 101]
        assert [bar.close for bar in later.trade["AAA"]] == [102, 101]
        sealed, = snapshot_decisions(snapshot, events, warmup_start_ms=0, funding_start_ms=0,
                                     profile=FeatureProfile("causal", ()), private_root=tmp_path)
        assert sealed.candle is not None and sealed.candle.bar.close == 101
        embedded = snapshot.coverage()
        assert isinstance(embedded, dict)
        assert [item["totals"] for item in embedded["candle_coverage"]] == [{"verified_complete": 2}]
    repeated = store.audit(replay_lease, reference)["coverage"]
    assert isinstance(repeated, dict)
    assert repeated["candle_coverage"] == embedded["candle_coverage"]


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
    store = DatasetStore(Registry(location), tmp_path, "research-root", quota_bytes=1 << 31, clock=lambda: 3 * W)
    grant = lease()
    source = FixtureSource(grant.grant.source, (trade(),))
    first = await store.extract(grant, source, tmp_path / "first")
    replay = lease("run-development", first)
    with store.open_snapshot(replay, first) as verified:
        embedded = verified.coverage()
    before = store.audit(replay, first)
    restarted = DatasetStore(Registry(location), tmp_path, "research-root", quota_bytes=1 << 31, clock=lambda: 3 * W)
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


@pytest.mark.asyncio
async def test_long_candle_warmup_does_not_widen_the_registered_funding_window(tmp_path: Path) -> None:
    events = Span(start=0, end=4 * W)
    evidence = Span(start=0, end=5 * W)
    windows = (ReadWindow(family="lifetime", event=Span(start=0, end=1), evidence=evidence),
               ReadWindow(family="trade", event=events, evidence=evidence),
               ReadWindow(family="funding", event=events, evidence=evidence))
    base = lease()
    grant = base.grant.model_copy(update={"evaluation": events, "windows": windows,
                                          "closed_through_ms": events.end, "development_end_ms": evidence.end})

    def scoped(operation: Operation, reference: SnapshotRef | None = None) -> ReadLease:
        authorized = grant.model_copy(update={"snapshots": () if reference is None else (reference,)})
        plan = base.plan.model_copy(update={"evaluation": events, "windows": windows, "snapshot": reference,
                                            "grant_sha256": authorized.sha256})
        active = ActivePolicy(requester=authorized.requester, grants=(authorized,), protected=())
        return authorize(plan, lambda: active, operation, clock=lambda: 5 * W)

    listing = SourceRow("lifetime", "AAA", 0, "listing", "listed", 0, 0, 0, "fixture",
                        (0, events.end, "generation", "fixture", None, None))
    inputs = [listing, *(trade(opened=slot * W) for slot in range(4))]
    for due, rate in ((W, .09), (2 * W, .01)):
        inputs.append(SourceRow("funding", "AAA", due, "schedule", f"schedule-{due}", due, due, due, "fixture",
                                (None, None, None, "regular_settlement", due + W, due, None, None)))
        inputs.append(SourceRow("funding", "AAA", due, "regular", f"rate-{due}", due, due, due, "fixture",
                                (rate, 100., "reported", "regular_settlement", None, due, None, None)))
    # A schedule for an earlier due is late enough to enter the clock query. It must still
    # stay out of the separately bounded funding input stream.
    inputs.append(SourceRow("funding", "AAA", W, "schedule", "late-earlier-schedule", 2 * W, 2 * W, 2 * W, "fixture",
                            (None, None, None, "regular_settlement", 2 * W, 2 * W, f"schedule-{W}", None)))
    store = DatasetStore(Registry(tmp_path / "registry.sqlite"), tmp_path, "research-root", quota_bytes=1 << 24)
    reference = await store.extract(scoped("snapshot"),
                                    FixtureSource(grant.source, tuple(sorted(inputs, key=SourceRow.sort_prefix))),
                                    tmp_path / "snapshot")
    with store.open_snapshot(scoped("run-development", reference), reference) as verified:
        sealed = list(snapshot_decisions(
            verified, events, warmup_start_ms=0, funding_start_ms=2 * W,
            profile=FeatureProfile("funding-window", ("settled_funding_rate.v1",)),
            private_root=tmp_path,
        ))
    assert [item.close_ms for item in sealed] == [W, 2 * W, 3 * W]
    assert sealed[0].snapshot.values[-1] is None and sealed[0].snapshot.abstain
    assert sealed[1].snapshot.values[-1] == .01 and not sealed[1].snapshot.abstain
