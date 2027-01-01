"""Coverage oracle uses exact, independently declared UTC slots."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from docs.engineering.evidence.p1d_mandatory_cohort_probe import source_rows
from features.manifest import snapshot_bytes
from features.registry import FeatureProfile
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
)
from research.coverage import CoverageBuilder
from research.datasets import CoverageAuditFailed, SourceRow
from research.manifest import canonical_json
from research.registry import Registry
from research.replay import snapshot_decisions
from research.runner import Coordinator
from tests.test_p1d_runner import span
from tests.test_p1d_snapshots import FixtureSource, trade

W = BAR_MS


def test_old_gap_and_partial_repair_leave_unknown_quality() -> None:
    sweep = ReadWindow(family="trade", event=Span(start=0, end=4 * W), evidence=Span(start=0, end=100 * W))
    listing = ReadWindow(family="lifetime", event=Span(start=0, end=W), evidence=sweep.evidence)
    proof = SourceRow("lifetime", "AAA", 0, "listing", "life", 0, 0, 0, "fixture",
                      (0, 4 * W, "gen", "fixture", None, None))

    def row(index: int, quality: str = "COMPLETE") -> SourceRow:
        close = (index + 1) * W
        return SourceRow("trade", "AAA", index * W, "candle", str(index), close, close, close,
                         "fixture", (100, 103, 99, 101, 2, 200, None, None, 1, quality, 1, 1,
                                     "fixture", False, None, None))

    original = CoverageBuilder(("AAA",))
    repaired = CoverageBuilder(("AAA",))
    for builder in (original, repaired):
        builder.scan(listing, (proof,))
    original.scan(sweep, (row(0), row(2, "UNKNOWN"), row(3)))
    before = original.report()
    repaired.scan(sweep, (row(0), row(1), row(2, "UNKNOWN"), row(3)))
    assert original.reports[0]["totals"] == {"verified_complete": 2, "missing": 1, "unknown_quality": 1}
    assert repaired.reports[0]["totals"] == {"verified_complete": 3, "unknown_quality": 1}
    assert original.report() == before
    without_proof = CoverageBuilder(("AAA",))
    without_proof.scan(sweep, (row(0),))
    assert without_proof.reports[0]["expected"] is None
    assert without_proof.reports[0]["totals"] == {"unknown_boundary": 4}


def test_proved_funding_schedule_changes_and_split_generation_attestations() -> None:
    scope = Span(start=0, end=6 * W)
    evidence = Span(start=0, end=9 * W)

    def life(kind: str, key: str, start: int | None, end: int | None, generation: str) -> SourceRow:
        return SourceRow("lifetime", "AAA", 0, kind, key, 0, 0, 0, "fixture",
                         (start, end, generation, "fixture", None, None))

    def funding(slot: int, kind: str, key: str, *, through: int | None = None,
                rate: float | None = None, price: str | None = None) -> SourceRow:
        due = slot * W
        return SourceRow("funding", "AAA", due, kind, key, due, due, due, "fixture",
                         (rate, None, price, "regular_settlement", through, due, None, None))

    audit = CoverageBuilder(("AAA", "BBB"))
    audit.scan(ReadWindow(family="lifetime", event=scope, evidence=evidence), (
        life("listing", "first-listed", 0, None, "first"),
        life("delivery", "first-delivery", None, 2 * W, "first"),
        life("generation", "second-listed", 3 * W, 6 * W, "second"),
    ))
    assert audit.candle_lifetime("AAA") == ((0, 2 * W), (3 * W, 6 * W))
    assert audit.candle_lifetime("BBB") is None
    audit.scan(ReadWindow(family="funding", event=scope, evidence=evidence), (
        funding(1, "schedule", "schedule-a", through=3 * W),
        funding(1, "regular", "rate-a", rate=.001, price="estimated"),
        funding(3, "schedule", "schedule-b", through=4 * W),
        funding(4, "schedule", "schedule-c", through=5 * W),
        funding(4, "conflict", "conflict-c"),
    ))
    first, second = audit.funding_windows
    assert first["expected"] is None
    assert first["unknown_schedule_intervals"] == [(0, W), (5 * W, 6 * W)]
    assert first["totals"] == {
        "proved_due": 3, "exact_rate": 1, "missing_exact_rate": 1, "conflict": 1, "estimated_price": 1,
    }
    assert second["unknown_schedule_intervals"] == [(0, 6 * W)]


@pytest.mark.asyncio
async def test_pending_funding_respects_closed_data_and_immutable_coverage(tmp_path: Path) -> None:
    identity = SourceIdentity(name="clock-fixture", venue="synthetic", network="testnet", retained_root="clocks")
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 39)),
        ReadWindow(family="trade", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="mark", event=span(0, 35), evidence=span(0, 39)),
        ReadWindow(family="funding", event=span(0, 38), evidence=span(0, 39)),
    )
    original_grant = ScopeGrant(
        grant_id="original", requester="fixture-owner", purpose="synthetic", source=identity,
        operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 35), windows=windows,
        development_end_ms=39 * W, closed_through_ms=35 * W, valid_until_ms=50 * W,
    )
    advance = original_grant.model_copy(update={"grant_id": "advanced", "closed_through_ms": 37 * W})
    policy = [ActivePolicy(requester=advance.requester, grants=(original_grant, advance), protected=())]
    rows = [row for row in await source_rows(original_grant, damage=False)
            if not (row.family == "funding" and row.kind == "regular" and row.event_ms == 35 * W)]
    for market in original_grant.markets:
        rows.append(SourceRow("funding", market, 36 * W, "schedule", "expected", 35 * W, 35 * W, 35 * W,
                              "proved-schedule", (None, None, None, "proved_schedule", 37 * W, 35 * W, None, None)))
    provider = FixtureSource(identity, tuple(sorted(rows, key=SourceRow.sort_prefix)))
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 39 * W)
    coordinator = Coordinator(registry, tmp_path, "clocks", lambda: policy[0],
                              quota_bytes=1 << 27, clock=lambda: 39 * W, sources={identity: provider})
    first = await coordinator.snapshot(original_grant.grant_id, tmp_path / "initial")
    original_audit = (tmp_path / "initial" / first.acquisition_id / "coverage.json").read_bytes()
    advanced = await coordinator.snapshot(advance.grant_id, tmp_path / "later")
    assert first.content_id != advanced.content_id and provider.opens == 2
    for current, reference, state in ((original_grant, first, "pending_settlement"),
                                       (advance, advanced, "missing_exact_rate")):
        reader = current.model_copy(update={"grant_id": f"read-{current.grant_id}", "snapshots": (reference,),
                                            "operations": ("run-development",)})
        policy[0] = ActivePolicy(requester=advance.requester, grants=(original_grant, advance, reader), protected=())
        lease = coordinator._lease(reader, "run-development", reference)
        actual = json.loads(canonical_json(coordinator.store.audit(lease, reference)))["coverage"]["funding_inventory"]
        with coordinator.store.open_snapshot(lease, reference) as snapshot:
            assert snapshot.manifest.closed_through_ms == current.closed_through_ms
            assert actual == snapshot.coverage()["funding_inventory"]
        for entry in actual:
            by_due = {item["due_ms"]: item for item in entry["due_records"]}
            assert by_due[35 * W]["state"] == "missing_exact_rate"
            assert by_due[36 * W]["state"] == state
            assert by_due[36 * W]["price_source"] is None
            assert entry["unknown_schedule_intervals"] == [[37 * W, 38 * W]]
    assert (tmp_path / "initial" / first.acquisition_id / "coverage.json").read_bytes() == original_audit


@pytest.mark.asyncio
async def test_later_acquisition_and_transport_do_not_change_causal_projection(tmp_path: Path) -> None:
    identity = SourceIdentity(name="availability-fixture", venue="synthetic", network="testnet", retained_root="clock")
    latest_windows = tuple(ReadWindow(family=family, event=span(0, stop), evidence=span(0, 40))
                           for family, stop in (("lifetime", 1), ("trade", 39), ("mark", 39), ("funding", 39)))
    latest = ScopeGrant(
        grant_id="latest", requester="fixture-owner", purpose="synthetic", source=identity,
        operations=("snapshot",), markets=("AAA", "BBB"), evaluation=span(0, 39), windows=latest_windows,
        development_end_ms=40 * W, closed_through_ms=39 * W, valid_until_ms=50 * W,
    )
    early_windows = tuple(item.model_copy(update={"event": span(0, min(item.event.end // W, 35)),
                                                  "evidence": span(0, 37)}) for item in latest_windows)
    early = latest.model_copy(update={"grant_id": "early", "evaluation": span(0, 35), "windows": early_windows,
                                     "closed_through_ms": 35 * W, "development_end_ms": 37 * W})
    policy = [ActivePolicy(requester=latest.requester, grants=(early, latest), protected=())]
    clock = [36 * W]
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: clock[0])
    rows = await source_rows(latest, damage=False)
    earlier = {window.family: window for window in early_windows}
    history = tuple(row for row in rows if row.event_ms < earlier[row.family].event.end
                    and row.received_ms is not None and row.received_ms < earlier[row.family].evidence.end)
    old_provider = FixtureSource(identity, history)
    coordinator = Coordinator(registry, tmp_path, "clock", lambda: policy[0],
                              quota_bytes=1 << 27, clock=lambda: clock[0], sources={identity: old_provider})
    old = await coordinator.snapshot(early.grant_id, tmp_path / "early")
    old_manifest = (tmp_path / "early" / old.acquisition_id / "snapshot-manifest.json").read_bytes()
    clock[0] = 40 * W
    late_provider = FixtureSource(identity, rows)
    coordinator = Coordinator(registry, tmp_path, "clock", lambda: policy[0],
                              quota_bytes=1 << 27, clock=lambda: clock[0], sources={identity: late_provider})
    later = await coordinator.snapshot(latest.grant_id, tmp_path / "late")
    assert (old.content_id, old.manifest_sha256) != (later.content_id, later.manifest_sha256)
    private = tmp_path / "private"
    private.mkdir()
    profile = FeatureProfile("causal-prefix", ("close_return_1.v1",))
    old_prefix = {}
    for grant, reference, end in ((early, old, 18), (latest, later, 39)):
        reader = grant.model_copy(update={"grant_id": f"inspect-{grant.grant_id}", "snapshots": (reference,),
                                           "operations": ("run-development",)})
        policy[0] = ActivePolicy(requester=latest.requester, grants=(early, latest, reader), protected=())
        lease = coordinator._lease(reader, "run-development", reference)
        with coordinator.store.open_snapshot(lease, reference) as snapshot:
            amendments = [row.available_ms for row in snapshot.rows() if row.record_id == "late-amendment"]
            assert amendments == ([] if end == 18 else [38 * W])
            seen = list(snapshot_decisions(snapshot, span(6, end), warmup_start_ms=3 * W, funding_start_ms=0,
                                           profile=profile, private_root=private))
            assert max(item.close_ms for item in seen) == (end - 1) * W
            assert any(item.symbol == "AAA" and item.close_ms == 16 * W
                       and item.candle is not None and item.candle.bar.close == 103. for item in seen)
            for item in seen:
                if item.close_ms >= 18 * W:
                    continue
                key = item.symbol, item.close_ms
                view = json.loads(snapshot_bytes(item.snapshot))
                scope = view.pop("dataset_scope_sha256")
                if end == 18:
                    old_prefix[key] = scope, canonical_json(view)
                else:
                    old_scope, causal_bytes = old_prefix.pop(key)
                    assert scope != old_scope
                    assert canonical_json(view) == causal_bytes
    assert not old_prefix and old_provider.opens == late_provider.opens == 1
    assert (tmp_path / "early" / old.acquisition_id / "snapshot-manifest.json").read_bytes() == old_manifest


@pytest.mark.asyncio
async def test_interval_diagnostics_and_failed_audits_are_bounded(tmp_path: Path, monkeypatch) -> None:
    stop = 44
    identity = SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="coverage")
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, stop + 1)),
        ReadWindow(family="trade", event=span(0, stop), evidence=span(0, stop + 1)),
    )
    grant = ScopeGrant(
        grant_id="capture", requester="owner", purpose="synthetic", source=identity,
        operations=("snapshot",), markets=("AAA",), evaluation=span(0, stop), windows=windows,
        development_end_ms=(stop + 1) * W, closed_through_ms=stop * W, valid_until_ms=(stop + 8) * W,
    )
    listing = SourceRow("lifetime", "AAA", 0, "listing", "life", 0, 0, 0, "fixture",
                        (0, stop * W, "gen", "fixture", None, None))
    rows = (listing, *(trade(opened=slot * W) for slot in range(0, stop, 2)))
    provider = FixtureSource(identity, rows)
    clock = [(stop + 1) * W]
    policy = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    registry = Registry(tmp_path / "ledger.sqlite", clock=lambda: clock[0])
    coordinator = Coordinator(registry, tmp_path, "coverage", lambda: policy[0], quota_bytes=1 << 27,
                              clock=lambda: clock[0], sources={identity: provider})
    kept = await coordinator.snapshot("capture", tmp_path / "kept")
    saved = tmp_path / "kept" / kept.acquisition_id / "coverage.json"
    old_bytes = saved.read_bytes()
    coverage = json.loads(old_bytes)
    intervals = coverage["candle_coverage"][0]["intervals"]
    assert len(intervals) == 44
    assert [item["reason"] for item in intervals] == ["verified_complete", "missing"] * 22
    assert {item["first_discovery_ms"] for item in intervals} == {clock[0]}
    assert {item["last_verified_ms"] for item in intervals} == {clock[0]}
    diagnostics = coverage["diagnostics"]
    assert diagnostics["reason_totals"] == {"missing": 22, "verified_complete": 22}
    expected_examples = [(slot * W, (slot + 1) * W) for slot in range(1, 41, 2)]
    assert [(item["start_ms"], item["end_ms"]) for item in diagnostics["examples_by_reason"]["missing"]] == expected_examples

    reader = grant.model_copy(update={"grant_id": "inspect", "snapshots": (kept,), "operations": ("run-development",)})
    policy[0] = ActivePolicy(requester=grant.requester, grants=(grant, reader), protected=())
    replay = coordinator._lease(reader, "run-development", kept)
    clock[0] += W
    repeated = coordinator.store.audit(replay, kept)["coverage"]
    assert repeated["diagnostics"] == diagnostics
    assert {item["last_verified_ms"] for item in repeated["candle_coverage"][0]["intervals"]} == {clock[0]}

    monkeypatch.setattr("research.coverage.MAX_INTERVALS", 24)
    with pytest.raises(CoverageAuditFailed, match="coverage_interval_limit") as denied:
        coordinator.store.audit(replay, kept)
    result = coordinator.store.read_audit(replay, kept, denied.value.audit_id)
    assert result["verified_ms"] is None
    incomplete = result["coverage"]["diagnostics"]
    assert incomplete["complete"] is False and incomplete["terminal_reason"] == "coverage_interval_limit"
    assert 0 < incomplete["reason_totals"]["missing"] < 22
    assert len(incomplete["examples_by_reason"]["missing"]) <= 20
    with pytest.raises(ResearchError, match="coverage_interval_limit"):
        await coordinator.snapshot("capture", tmp_path / "over-budget")
    with closing(sqlite3.connect(registry.path)) as connection:
        failed, = connection.execute("SELECT id FROM acquisition_coverage_failures_v1").fetchone()
    assert json.loads(registry._acquisition_coverage_failure(failed)) == incomplete
    assert provider.opens == 2 and not (tmp_path / "over-budget").exists() and saved.read_bytes() == old_bytes
