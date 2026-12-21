"""Decision-clock, batch, authorization and manifest acceptance scenarios."""

import os
import subprocess
import sys
from dataclasses import replace
from random import Random

import pytest

from features.contracts import (
    FeatureSnapshotRejected,
    FundingObservation,
    LifetimeObservation,
    MarketKey,
    StreamKey,
)
from features.engine import FeatureEngine, replay
from features.inputs import FAMILIES
from features.manifest import scope_sha256, snapshot_bytes
from features.registry import CANDLE_ONLY, FEATURE_NAMES, FUNDING_DEPENDENT, Parameters
from tests.p1c_cases import HOUR, A, B, authorized, candle, evidence, feed

CANDLES = StreamKey(A, "candle")
FUNDING = StreamKey(A, "funding")
LIFETIME = StreamKey(A, "lifetime")
SMALL = Parameters(atr=3, ema=3, adx=3, volume=3, donchian=3)


def _funding(request, due, kind="regular", *, available=None, key=A, rate=.0001, record_id=None, **options):
    event = due - 1 if kind == "schedule" else due
    if kind == "schedule" and "covered_until_ms" not in options:
        options["covered_until_ms"] = request.end_ms
    return FundingObservation(evidence(request, event, record_id or f"{due}/{kind}", key=key, available=available),
                              due, kind, rate if kind == "regular" else None, **options)


def _watermark(engine, decision, keys=(A,)):
    for key in keys:
        for family in FAMILIES:
            engine.watermark(StreamKey(key, family), decision)


def _input_rows(request, key, count, seed=26):
    rng = Random(seed)
    return [candle(request, i, key=key, values=(100, 101 + rng.randrange(10), 95, 100, 99 + i % 4))
            for i in range(count)]


def _replay(scope, request, rows, profile=CANDLE_ONLY, parameters=SMALL):
    return list(replay(scope, request, feed(request, rows), profile, parameters))


@pytest.mark.parametrize("seed", [21, 326, 20261221])
def test_a02_a03_a04_seeded_incremental_parity_and_future_poisoning(seed):
    second_tf = MarketKey("A", "4h")
    scope, request = authorized(A, B, second_tf, bars=32)
    rng = Random(seed)
    prefix_n = rng.randrange(10, 18)
    cutoff = prefix_n * HOUR
    due = HOUR + 10
    records = {
        CANDLES: _input_rows(request, A, 32, seed),
        StreamKey(B, "candle"): _input_rows(request, B, 32, seed + 1),
        StreamKey(second_tf, "candle"): _input_rows(request, second_tf, 8, seed + 2),
        FUNDING: [_funding(request, due, "schedule"), _funding(request, due, available=due + 1)],
    }
    poisoned = dict(records)
    first = records[CANDLES][0]
    late = replace(first, evidence=replace(first.evidence, record_id="poison", observed_ms=cutoff + 1,
                                           available_ms=cutoff + 1), bar=replace(first.bar, high=1e308),
                   supersedes=first.evidence.record_id)
    poisoned[CANDLES] = [*records[CANDLES][:prefix_n], late, *records[CANDLES][prefix_n:]]
    poisoned[FUNDING] = [*records[FUNDING], _funding(request, due, "conflict", available=cutoff + 1)]
    poisoned[LIFETIME] = [LifetimeObservation(evidence(request, 1, "late-lifetime", available=cutoff + 1),
                                               "g1", tradable_until_ms=cutoff + 2 * HOUR)]
    baseline = _replay(scope, replace(request, end_ms=cutoff + 1), records)
    longer = _replay(scope, request, poisoned)
    assert [snapshot_bytes(s) for s in baseline] == [snapshot_bytes(s) for s in longer if s.decision_ms <= cutoff]
    assert [s.snapshot_sha256 for s in baseline] == [s.snapshot_sha256 for s in longer if s.decision_ms <= cutoff]
    engine = FeatureEngine(scope, request, parameters=SMALL)
    indexes = dict.fromkeys(poisoned, 0)
    incremental = []
    for decision, markets in engine.decisions():
        order = list(markets)
        rng.shuffle(order)
        for key in order:
            for family in reversed(FAMILIES):
                stream = StreamKey(key, family)
                for item in poisoned.get(stream, ())[indexes.get(stream, 0):]:
                    if item.evidence.available_ms > decision:
                        break
                    engine.ingest(stream, item)
                    indexes[stream] += 1
                engine.watermark(stream, decision)
        incremental.extend(engine.seal(decision))
    assert incremental == longer
    assert engine.notices["late_candle_observation"] == 1
    assert engine.snapshot("B", "1h", 32 * HOUR) == next(
        row for row in reversed(longer) if row.symbol == "B"
    )


@pytest.mark.parametrize("difference", [-1, 0, 1])
def test_a05_a10_funding_boundary_issue_and_no_old_rate_fallback(difference):
    scope, request = authorized(bars=4)
    due, following = HOUR - 2000, 3 * HOUR - 1
    records = {
        CANDLES: _input_rows(request, A, 4),
        FUNDING: [_funding(request, due, "schedule"), _funding(request, due, available=HOUR + difference),
                  _funding(request, due, "special", available=2 * HOUR + 1),
                  _funding(request, following, "schedule"),
                  _funding(request, following, available=4 * HOUR, rate=0)],
    }
    records[FUNDING].sort(key=lambda item: item.evidence.available_ms)
    one, two, three, four = _replay(scope, request, records)
    assert one.values[-1] == (None if difference == 1 else .0001)
    assert two.values[-1] == .0001
    assert three.reasons[-1] == "missing_funding_settlement"
    assert four.values[-1] == 0


def test_a05_watermark_after_cutoff_and_behind_watermark_are_different():
    scope, request = authorized(bars=3)
    engine = FeatureEngine(scope, request)
    base = FeatureEngine(scope, request)
    record = candle(request, 0)
    for target in (engine, base):
        target.ingest(CANDLES, record)
        target.ingest(FUNDING, _funding(request, HOUR - 10, "schedule"))
    engine.ingest(FUNDING, _funding(request, HOUR - 10, available=HOUR + 1))
    _watermark(engine, 2 * HOUR)
    _watermark(base, HOUR)
    first, = engine.seal(HOUR)
    assert (first,) == base.seal(HOUR)
    assert first.reasons[-1] == "missing_funding_settlement"
    engine.ingest(CANDLES, candle(request, 1))
    second, = engine.seal(2 * HOUR)
    assert second.reasons[0] == "input_stream_failed" and second.values[-1] == .0001


@pytest.mark.parametrize(
    ("times", "reason"),
    [
        ((HOUR - 1, HOUR - 1, HOUR - 1), "invalid_candle_clock"),
        ((HOUR, HOUR - 1, HOUR), "input_stream_failed"),
        ((HOUR, HOUR + 1, HOUR), "input_stream_failed"),
    ],
)
def test_a05_ongoing_candle_and_contradictory_clocks_are_isolated(times, reason):
    scope, request = authorized(A, B, bars=2)
    first = candle(request, 0)
    event, observed, available = times
    malformed = replace(first, evidence=replace(first.evidence, event_ms=event, observed_ms=observed,
                                                available_ms=available))
    healthy = StreamKey(B, "candle")
    a, b, *_ = _replay(scope, request, {CANDLES: [malformed], healthy: [candle(request, 0, key=B)]})
    assert a.reasons[7] == reason
    assert b.values[7] == pytest.approx(.4)


def test_a05_registered_decision_lag_admits_equality_and_keeps_close_separate():
    scope, request = authorized(bars=4, evidence_class="qualified_development")
    source = {CANDLES: [candle(request, 0, available=HOUR + 13), candle(request, 1, available=2 * HOUR + 14)]}
    with pytest.raises(FeatureSnapshotRejected, match="unregistered_decision_timing"):
        _replay(scope, request, source)
    profile = replace(CANDLE_ONLY, decision_lag_ms=13, timing_evidence_ref="test-consumer-lag")
    first, second, *_ = _replay(scope, request, source, profile)
    assert first.decision_ms == first.max_available_ms == HOUR + 13
    assert first.input_provenance[7].last_event_ms == HOUR
    assert first.values[7] == pytest.approx(.4)
    assert second.decision_ms == 2 * HOUR + 13 and second.reasons[7] == "missing_candle"


def test_a06_a07_gaps_rewarm_and_only_timely_repairs_are_admitted():
    scope, request = authorized(bars=11)
    values = (100, 103, 99, 102, 100)
    rows = [candle(request, i, values=tuple(value + i if j < 4 else value for j, value in enumerate(values)))
            for i in range(11)]
    old = replace(rows[3], quality="UNKNOWN")
    early = replace(rows[1], recovered=True, supersedes="partial",
                    evidence=replace(rows[1].evidence, record_id="timely"))
    partial = replace(rows[1], quality="INCOMPLETE", evidence=replace(rows[1].evidence, record_id="partial"))
    late = replace(rows[3], recovered=True, supersedes=old.evidence.record_id,
                   evidence=replace(old.evidence, record_id="late", available_ms=4 * HOUR + 1))
    result = _replay(scope, request, {CANDLES: [rows[0], early, partial, rows[2], old, late, *rows[4:]]})
    assert result[0].reasons[2] == "warmup"
    assert "recovered_candle" in result[1].quality_flags and result[1].values[0] is not None
    assert result[3].reasons[0] == "unknown_candle_quality"
    assert result[4].reasons[0] == "warmup" and result[4].values[7] is not None
    assert result[5].values[0] > 0 and result[6].values[2] is None and result[7].values[2] is not None
    assert result[9].values[5] == 100


def test_a09_conflict_duplicate_and_fatal_ordering_isolate_healthy_keys():
    scope, request = authorized(A, B, bars=4)
    rows = _input_rows(request, A, 4)
    conflict = replace(rows[1], bar=replace(rows[1].bar, high=999),
                       evidence=replace(rows[1].evidence, record_id="unsupported-version"))
    duplicate = replace(rows[0], evidence=replace(rows[0].evidence, record_id="zz-equivalent"))
    b_rows = _input_rows(request, B, 4)
    outcomes = _replay(scope, request, {CANDLES: [duplicate, *rows[:2], conflict, *rows[2:]],
                                       StreamKey(B, "candle"): b_rows})
    normal = _replay(scope, request, {CANDLES: rows, StreamKey(B, "candle"): b_rows})
    assert outcomes[0] == normal[0]
    assert outcomes[2].reasons[0] == "conflicting_observation"
    assert outcomes[1::2] == normal[1::2]
    engine = FeatureEngine(scope, request, parameters=SMALL)
    engine.ingest(CANDLES, rows[1])
    engine.ingest(CANDLES, rows[0])
    engine.ingest(StreamKey(B, "candle"), b_rows[0])
    _watermark(engine, HOUR, (A, B))
    a, b = engine.seal(HOUR)
    assert a.reasons[0] == "input_stream_failed" and b == normal[1]


def test_a10_ineligible_funding_sources_and_conflicts():
    scope, request = authorized(bars=4)
    due = HOUR - 1
    records = [_funding(request, due, "schedule"),
               _funding(request, due, source_kind="indicative_snapshot"),
               _funding(request, due, available=HOUR + 1, rate=0),
               _funding(request, due, "conflict", available=2 * HOUR + 1)]
    result = _replay(scope, request, {FUNDING: records})
    assert [row.reasons[-1] for row in result] == ["missing_funding_settlement", None, "funding_conflict",
                                                 "funding_conflict"]


def test_a10_funding_expires_when_as_of_schedule_coverage_ends():
    scope, request = authorized(bars=4)
    due = HOUR - 1
    explicit = [_funding(request, due, "schedule", covered_until_ms=2 * HOUR), _funding(request, due, rate=0)]
    first, second, *_ = _replay(scope, request, {FUNDING: explicit})
    assert first.values[-1] == 0
    assert second.reasons[-1] == "funding_schedule_unknown"


def test_a10_requires_schedule_and_regular_rate_without_settlement_price():
    scope, request = authorized(bars=4)
    due = HOUR - 1
    rate = _funding(request, due, rate=-.0002)
    assumed = _funding(request, due, source_kind="assumed", rate=.5)
    schedule = _funding(request, due, "schedule")
    assert _replay(scope, request, {FUNDING: [rate]})[0].reasons[-1] == "funding_schedule_unknown"
    assert _replay(scope, request, {FUNDING: [schedule, assumed]})[0].reasons[-1] == "missing_funding_settlement"
    assert _replay(scope, request, {FUNDING: [schedule, assumed, rate]})[0].values[-1] == -.0002


@pytest.mark.parametrize("reverse", [False, True])
def test_a02_a09_funding_schedule_tie_matches_with_ahead_of_seal_delivery(reverse):
    scope, request = authorized(bars=4)
    due = 2 * HOUR - 10
    schedule = _funding(request, due, "schedule", record_id="a", covered_until_ms=4 * HOUR)
    other = _funding(request, due, "schedule", record_id="z", covered_until_ms=3 * HOUR)
    records = [other, schedule] if reverse else [schedule, other]
    records.append(_funding(request, due, rate=-.0002))
    batch = _replay(scope, request, {FUNDING: records}, parameters=SMALL)
    engine = FeatureEngine(scope, request, parameters=SMALL)
    for index, (decision, _) in enumerate(engine.decisions()):
        if index == 0:
            for item in records:
                engine.ingest(FUNDING, item)
        _watermark(engine, max(decision, 2 * HOUR))
        assert engine.seal(decision) == (batch[index],)
    assert batch[0].reasons[-1] == "funding_schedule_unknown"
    assert batch[2].values[-1] == -.0002
    assert batch[3].reasons[-1] == "funding_schedule_unknown"


def test_a11_lifetime_and_network_isolation():
    scope, request = authorized(bars=4)
    lifetime = LifetimeObservation(evidence(request, 1, "listing"), "generation", HOUR, 4 * HOUR)
    rows = _input_rows(request, A, 4)
    result = _replay(scope, request, {CANDLES: rows, LIFETIME: [lifetime]})
    assert [snapshot.decision_ms for snapshot in result] == [2 * HOUR, 3 * HOUR]
    assert result[0].values[0] is None and result[1].values[0] == 0
    scope2, request2 = authorized(bars=4, network="testnet")
    assert scope_sha256(scope) != scope_sha256(scope2)
    with pytest.raises(FeatureSnapshotRejected, match="source_binding_mismatch"):
        _replay(scope2, request2, {CANDLES: rows})


def test_a12_masks_and_identity_versioning():
    scope, request = authorized(bars=6)
    rows = [candle(request, i, buy=None) for i in range(6)]
    rows[-1] = replace(rows[-1], bar=replace(rows[-1].bar, volume=float("inf")))
    due = 4 * HOUR - 1
    funding = [_funding(request, due, "schedule"), _funding(request, due, available=5 * HOUR, rate=0)]
    source = {CANDLES: rows, FUNDING: funding}
    only = _replay(scope, request, source, CANDLE_ONLY)
    dependent = _replay(scope, request, source, FUNDING_DEPENDENT)
    assert len(FEATURE_NAMES) == 11 and all(len(snapshot.values) == 11 for snapshot in only)
    assert only[3].values == dependent[3].values
    assert not only[3].abstain and dependent[3].required_missing == ("settled_funding_rate.v1",)
    assert not dependent[4].abstain and dependent[4].values[7] is None and dependent[4].values[-1] == 0
    assert only[5].required_missing == dependent[5].required_missing == ("relative_volume.v1",)
    assert only[3].manifest_sha256 != dependent[3].manifest_sha256
    assert _replay(scope, request, source, parameters=replace(SMALL, atr=1))[3].manifest_sha256 != only[3].manifest_sha256
    with pytest.raises(FeatureSnapshotRejected, match="future_snapshot_dependency"):
        snapshot_bytes(replace(only[3], max_available_ms=only[3].decision_ms + 1))
    with pytest.raises(FeatureSnapshotRejected, match="unsupported_feature_version"):
        snapshot_bytes(replace(only[3], feature_set_version="unknown"))
    altered = dict(source)
    altered[CANDLES] = [replace(rows[0], bar=replace(rows[0].bar, high=111)), *rows[1:]]
    assert _replay(scope, request, altered)[3].snapshot_sha256 != only[3].snapshot_sha256


def test_a12_equal_cutoffs_have_canonical_order_under_distinct_hash_seeds():
    probe = """
from features.contracts import MarketKey, StreamKey
from features.engine import replay
from tests.p1c_cases import A, B, HOUR, authorized, candle, feed
four = MarketKey("A", "4h")
scope, request = authorized(*set((B, four, A)), bars=4)
data = {StreamKey(key, "candle"): [candle(request, i, key=key)
        for i in range(1 if key == four else 4)] for key in request.markets}
for result in replay(scope, request, feed(request, data)):
    if result.decision_ms == 4 * HOUR:
        print(result.symbol, result.timeframe, result.snapshot_sha256)
"""
    results = [subprocess.check_output([sys.executable, "-B", "-c", probe],
                                       env=dict(os.environ, PYTHONHASHSEED=seed), text=True)
               for seed in ("13", "57")]
    assert results[0] == results[1]
    assert [line.split()[:2] for line in results[0].splitlines()] == [["A", "1h"], ["A", "4h"], ["B", "1h"]]


def test_a06_a13_invalid_ohlc_volume_and_funding_serialize_without_nonfinite_values():
    scope, request = authorized(bars=7)
    rows = _input_rows(request, A, 7)
    rows[3] = replace(rows[3], bar=replace(rows[3].bar, low=float("nan")))
    rows[4] = replace(rows[4], bar=replace(rows[4].bar, taker_buy_volume=float("inf")))
    rows[5] = replace(rows[5], bar=replace(rows[5].bar, open_time_ms=5 * HOUR + 1))
    due = 2 * HOUR
    result = _replay(scope, request, {CANDLES: rows, FUNDING: [
        _funding(request, due, "schedule"), _funding(request, due, rate=float("nan")),
    ]})
    assert result[1].reasons[-1] == "invalid_funding_rate" and result[1].values[0] == 0
    assert result[3].reasons[0] == "invalid_ohlc"
    assert result[4].reasons[7] == "invalid_taker_buy_volume"
    assert result[5].reasons[0] == "missing_candle" and result[6].reasons[0] == "warmup"
    assert all(b"NaN" not in snapshot_bytes(row) and b"Infinity" not in snapshot_bytes(row) for row in result)


def test_a14_candle_funding_revision_and_buffer_bounds():
    scope, request = authorized(A, B, bars=6)
    rows = [candle(request, 0, record_id=str(i), values=(100, 101 + i, 99, 100, 100)) for i in range(7)]
    engine = FeatureEngine(scope, request)
    for row in rows:
        engine.ingest(CANDLES, row)
    slot = engine._markets[A].slots[HOUR]
    assert slot.revisions.overflow and len(slot.revisions.candidates) == 0
    due = HOUR - 10
    engine.ingest(FUNDING, _funding(request, due, "schedule"))
    for index in range(7):
        engine.ingest(FUNDING, _funding(request, due, rate=.01 * index, record_id=f"rate-{index}"))
    engine.ingest(StreamKey(B, "candle"), candle(request, 0, key=B))
    _watermark(engine, HOUR, (A, B))
    a, b = engine.seal(HOUR)
    assert a.reasons[0] == a.reasons[-1] == "revision_limit_exceeded"
    assert b.values[7] == pytest.approx(.4)
    # A conforming future candle cannot be buffered before its own close. The
    # offered fourth decision is therefore beyond the permitted lookahead.
    engine.ingest(CANDLES, candle(request, 3))
    engine.ingest(FUNDING, _funding(request, 4 * HOUR, "schedule"))
    _watermark(engine, 2 * HOUR, (A, B))
    a, b = engine.seal(2 * HOUR)
    assert a.reasons[0] == a.reasons[-1] == "input_stream_failed"
    assert b.reasons[0] == "missing_candle"


@pytest.mark.parametrize("denied", ["purpose", "protected", "decision_window", "warmup", "funding", "identity", "manifest"])
def test_a16_scope_rejection_precedes_source_open(denied):
    scope, request = authorized(bars=5)

    def fail(_):
        pytest.fail("unauthorized source was opened")

    approved = replace(feed(request, {}), open=fail)
    options = {}
    if denied == "purpose":
        request = replace(request, purpose="exploratory_development")
    elif denied == "protected":
        scope = replace(scope, protected_intervals=((0, HOUR),))
        request = replace(request, scope_sha256=scope_sha256(scope))
        approved = replace(approved, scope_sha256=request.scope_sha256)
    elif denied == "decision_window":
        request = replace(request, end_ms=scope.end_ms + 1)
    elif denied == "warmup":
        request = replace(request, warmup_start_ms=-1)
    elif denied == "funding":
        request = replace(request, funding_start_ms=-1)
    elif denied == "identity":
        approved = replace(approved, source="substituted")
    else:
        options["expected_manifest"] = "incorrect"
    with pytest.raises(FeatureSnapshotRejected):
        list(replay(scope, request, approved, **options))


def test_a16_latest_rows_remain_unavailable_in_both_evidence_classes():
    for purpose in ("qualified_development", "exploratory_development"):
        scope, request = authorized(bars=4, evidence_class=purpose)
        rows = [replace(row, evidence=replace(row.evidence, available_ms=None, availability_ref=None))
                for row in _input_rows(request, A, 4)]
        profile = replace(CANDLE_ONLY, timing_evidence_ref="synthetic-qualification-fixture")
        outputs = _replay(scope, request, {CANDLES: rows}, profile)
        assert all(row.abstain and row.max_available_ms is None and row.evidence_class == purpose for row in outputs)


def test_a14_provider_key_cap_precedes_setting_up_iterators():
    keys = tuple(MarketKey(f"M{i}", "1h") for i in range(2001))
    scope, request = authorized(*keys, bars=1)
    with pytest.raises(FeatureSnapshotRejected, match="unauthorized_markets"):
        list(replay(scope, request, replace(feed(request, {}), open=lambda _: pytest.fail("source opened"))))
