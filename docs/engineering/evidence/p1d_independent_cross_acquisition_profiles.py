"""Verify simultaneous required/optional availability profiles across retained acquisitions."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from docs.engineering.evidence.p1d_mandatory_cohort_probe import source_rows
from features.manifest import snapshot_bytes
from features.registry import FEATURE_NAMES, FeatureProfile
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Family,
    ReadWindow,
    ScopeGrant,
    SourceIdentity,
)
from research.datasets import SourceRow
from research.manifest import canonical_json
from research.registry import Registry
from research.replay import SealedDecisionInput, decisions, snapshot_decisions
from research.runner import Coordinator
from tests.test_p1d_runner import span
from tests.test_p1d_snapshots import FixtureSource

W = BAR_MS


class Recorder:
    def __init__(self) -> None:
        self.observed: set[tuple[str, int]] = set()

    def reset(self, symbol: str) -> None:
        pass

    def observe(self, item: SealedDecisionInput) -> None:
        self.observed.add((item.symbol, item.close_ms))


async def verify(tmp_path: Path) -> dict[str, object]:
    identity = SourceIdentity(name="availability-fixture", venue="synthetic", network="testnet", retained_root="clock")
    stops: tuple[tuple[Family, int], ...] = (("lifetime", 1), ("trade", 39), ("mark", 39), ("funding", 39))
    latest_windows = tuple(ReadWindow(family=family, event=span(0, stop), evidence=span(0, 40))
                           for family, stop in stops)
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
    raw = await source_rows(latest, damage=False)
    variants = []
    for row in raw:
        if row.family == "trade" and row.event_ms == 8 * W:
            if row.symbol == "AAA":
                row = replace(row, payload=(*row.payload[:6], None, None, *row.payload[8:]))
            else:
                row = replace(row, available_ms=None, availability_ref=None,
                              payload=(*row.payload[:-1], "unproved-consumer-visibility"))
        variants.append(row)
    rows = tuple(sorted(variants, key=SourceRow.sort_prefix))
    earlier = {window.family: window for window in early_windows}
    history = tuple(row for row in rows if row.event_ms < earlier[row.family].event.end
                    and row.received_ms is not None and row.received_ms < earlier[row.family].evidence.end)
    old_provider = FixtureSource(identity, history)
    coordinator = Coordinator(registry, tmp_path, "clock", lambda: policy[0],
                              quota_bytes=1 << 27, clock=lambda: clock[0], sources={identity: old_provider})
    old = await coordinator.snapshot(early.grant_id, tmp_path / "early")
    old_root = tmp_path / "early" / old.acquisition_id
    old_artifacts = {name: (old_root / name).read_bytes()
                     for name in ("snapshot-manifest.json", "coverage.json")}
    clock[0] = 40 * W
    late_provider = FixtureSource(identity, rows)
    coordinator = Coordinator(registry, tmp_path, "clock", lambda: policy[0],
                              quota_bytes=1 << 27, clock=lambda: clock[0], sources={identity: late_provider})
    later = await coordinator.snapshot(latest.grant_id, tmp_path / "late")
    assert (old.content_id, old.manifest_sha256) != (later.content_id, later.manifest_sha256)
    private = tmp_path / "private"
    private.mkdir()
    return_idx = FEATURE_NAMES.index("close_return_1.v1")
    taker_idx = FEATURE_NAMES.index("taker_buy_imbalance.v1")
    profiles = (
        FeatureProfile("optional-taker-buy", ("close_return_1.v1",)),
        FeatureProfile("required-taker-buy", ("close_return_1.v1", "taker_buy_imbalance.v1")),
    )
    old_prefix: dict[tuple[str, str, int], tuple[str, bytes]] = {}
    checks = 0
    repairs = []
    for grant, reference, end in ((early, old, 18), (latest, later, 39)):
        reader = grant.model_copy(update={"grant_id": f"inspect-{grant.grant_id}", "snapshots": (reference,),
                                           "operations": ("run-development",)})
        policy[0] = ActivePolicy(requester=latest.requester, grants=(early, latest, reader), protected=())
        lease = coordinator._lease(reader, "run-development", reference)
        with coordinator.store.open_snapshot(lease, reference) as snapshot:
            amendments = [row.available_ms for row in snapshot.rows() if row.record_id == "late-amendment"]
            assert amendments == ([] if end == 18 else [38 * W])
            repairs.extend(amendments)
            proofs = [row for row in snapshot.rows() if row.family == "trade"
                      and row.symbol == "BBB" and row.event_ms == 8 * W]
            assert len(proofs) == 1
            assert proofs[0].received_ms == 9 * W
            assert proofs[0].available_ms is None and proofs[0].availability_ref is None
            counts = {(report["market"], report["window"]["family"]): report["totals"]
                      for report in json.loads(canonical_json(snapshot.coverage()))["candle_coverage"]}
            expected = 35 if end == 18 else 39
            assert counts["AAA", "trade"] == {"verified_complete": expected}
            assert counts["BBB", "trade"] == {"verified_complete": expected - 1, "unknown_quality": 1}
            for index, profile in enumerate(profiles):
                seen = list(snapshot_decisions(
                    snapshot, span(6, end), warmup_start_ms=3 * W, funding_start_ms=0,
                    profile=profile, private_root=private,
                ))
                by_key = {(item.symbol, item.close_ms): item for item in seen}
                assert max(item.close_ms for item in seen) == (end - 1) * W
                retained = by_key["AAA", 16 * W]
                assert retained.candle is not None and retained.candle.bar.close == 103.
                missing = by_key["AAA", 9 * W]
                assert missing.candle is not None and missing.snapshot.values[return_idx] is not None
                assert missing.snapshot.values[taker_idx] is None
                assert missing.snapshot.abstain is bool(index)
                unproved = by_key["BBB", 9 * W]
                assert unproved.candle is None and unproved.snapshot.abstain
                recorder = Recorder()
                ledger = {(item.symbol, item.cutoff_ms): item
                          for item in decisions(seen, recorder, span(6, end))}
                assert (("AAA", 9 * W) in recorder.observed) is (index == 0)
                assert ("BBB", 9 * W) not in recorder.observed
                assert ledger["AAA", 9 * W].reason == (None if index == 0 else "required_features_unavailable")
                assert ledger["BBB", 9 * W].reason == "decision_candle_unavailable"
                for item in seen:
                    if item.close_ms >= 18 * W:
                        continue
                    key = profile.profile_id, item.symbol, item.close_ms
                    view = json.loads(snapshot_bytes(item.snapshot))
                    scope = view.pop("dataset_scope_sha256")
                    if end == 18:
                        old_prefix[key] = scope, canonical_json(view)
                    else:
                        old_scope, causal_bytes = old_prefix.pop(key)
                        assert scope != old_scope
                        assert canonical_json(view) == causal_bytes
                        checks += 1
    assert not old_prefix and old_provider.opens == late_provider.opens == 1
    assert all((old_root / name).read_bytes() == content for name, content in old_artifacts.items())

    return {
        "prefix_decisions_compared": checks,
        "profiles": [profile.profile_id for profile in profiles],
        "distinct_acquisition_ids": [old.acquisition_id, later.acquisition_id],
        "withheld_amendment_available_ms": repairs,
        "receipt_without_visibility_ms": 9 * W,
        "prior_close": 103.0,
        "original_audit_immutable": True,
        "original_manifest_immutable": True,
        "healthy_return_with_missing_optional_taker_buy": True,
        "abstention_with_missing_required_taker_buy": True,
        "both_profiles_abstain_without_consumer_visibility": True,
        "strategy_callback_guards_verified": True,
        "real_data": 0,
        "official_seeds": 0,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="p1d-cross-acquisition-") as tmp:
        print(json.dumps(asyncio.run(verify(Path(tmp))), indent=2))
