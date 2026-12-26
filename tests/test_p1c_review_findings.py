"""Independent-review regressions for the P1-C feature boundary."""

from dataclasses import replace
from itertools import permutations
from random import Random

import pytest

from features.contracts import (
    FeatureSnapshotRejected,
    LifetimeObservation,
    MarketKey,
    StreamKey,
)
from features.engine import FeatureEngine, replay
from features.inputs import funding_attestation
from features.manifest import snapshot_bytes
from features.registry import CANDLE_ONLY, FUNDING_DEPENDENT, TIMEFRAMES
from tests.p1c_cases import HOUR, A, B, authorized, candle, evidence, feed
from tests.test_p1c_acceptance import (
    CANDLES,
    FUNDING,
    LIFETIME,
    SMALL,
    _funding,
    _input_rows,
    _watermark,
)


@pytest.mark.parametrize(("key", "start", "end", "lag"), [
    (A, HOUR, HOUR + HOUR // 2, 0),
    (A, HOUR, 2 * HOUR + 500, 1000),
    (MarketKey("A", "4h"), 4 * HOUR, 7 * HOUR + 31, 33),
    (MarketKey("A", "15m"), HOUR, HOUR + 23 * 60_000, 1000),
])
def test_r01_partial_candle_never_reaches_source_iteration(key, start, end, lag):
    width = TIMEFRAMES[key.timeframe]
    scope, request = authorized(key, protected_intervals=((end, end + width),))
    request = replace(request, start_ms=start + lag, warmup_start_ms=start + lag, end_ms=end)
    profile = replace(CANDLE_ONLY, decision_lag_ms=lag)
    rows = [candle(request, i, key=key) for i in range(1 + end // width)]
    pulled = []

    def read(window):
        if window.stream.family == "candle":
            for row in rows:
                opened = row.bar.open_time_ms
                if window.start_ms <= opened < window.end_ms:
                    pulled.append(opened)
                    assert opened + width <= end, "iterator read a candle overlapping protection"
                    yield row

    actual = list(replay(scope, request, replace(feed(request, {}), open=read), profile))
    expected = [row.bar.open_time_ms for row in rows if start - width <= row.bar.open_time_ms
                and row.bar.open_time_ms + width + lag < end]
    assert pulled == expected and len(actual) == len(expected)


def test_r01_incremental_rejects_candle_overlapping_protection():
    end = HOUR + HOUR // 2
    scope, request = authorized(protected_intervals=((end, 3 * HOUR),))
    engine = FeatureEngine(scope, replace(request, end_ms=end))
    with pytest.raises(FeatureSnapshotRejected, match="source_outside_read_window"):
        engine.ingest(CANDLES, candle(request, 1))


def test_r01_empty_read_window_is_skipped_and_inconsistent_lookahead_is_rejected():
    end = HOUR + HOUR // 2
    larger = MarketKey("A", "4h")
    scope, request = authorized(A, larger, protected_intervals=((end, 5 * HOUR),))
    request = replace(request, end_ms=end)
    larger_stream = StreamKey(larger, "candle")

    def read(window):
        assert window.stream != larger_stream
        if window.stream == CANDLES:
            yield candle(request, 0)

    inputs = replace(feed(request, {}), open=read)
    assert [row.decision_ms for row in replay(scope, request, inputs)] == [HOUR]

    def invalid(window):
        if window.stream == CANDLES:
            yield candle(request, 0)
            yield candle(request, 1)

    with pytest.raises(FeatureSnapshotRejected, match="source_outside_read_window"):
        next(replay(scope, request, replace(inputs, open=invalid)))


def test_r02_empty_lifetime_leaves_required_profile_unverified():
    scope, request = authorized(bars=6)
    empty = LifetimeObservation(evidence(request, 1, "empty"), "g1")
    rows = list(replay(scope, request, feed(request, {CANDLES: _input_rows(request, A, 6), LIFETIME: [empty]}),
                       replace(CANDLE_ONLY, require_lifetime=True), SMALL))
    assert rows[-1].abstain
    assert rows[-1].required_missing == ("lifetime_unverified",)
    assert rows[-1].eligibility_provenance is None


@pytest.mark.parametrize("initial", [None, 0])
def test_r02_discovered_or_corrected_listing_discards_incompatible_state(initial):
    scope, request = authorized(bars=11)
    before = [] if initial is None else [LifetimeObservation(evidence(request, 1, "initial"), "g1", initial)]
    updated = LifetimeObservation(evidence(request, 2 * HOUR, "effective", available=5 * HOUR), "g1", 3 * HOUR)
    candles = _input_rows(request, A, 11)
    due = HOUR - 100
    next_due = 6 * HOUR - 50
    old_rates = [_funding(request, due, "schedule"), _funding(request, due)]
    rates = [*old_rates, _funding(request, next_due, "schedule"), _funding(request, next_due, rate=-.001)]
    common = {CANDLES: candles, FUNDING: rates}
    baseline = list(replay(scope, request, feed(request, {**common, LIFETIME: before}), parameters=SMALL))
    rows = list(replay(scope, request, feed(request, {**common, LIFETIME: [*before, updated]}), parameters=SMALL))
    assert [snapshot_bytes(s) for s in rows[:4]] == [snapshot_bytes(s) for s in baseline[:4]]
    assert rows[3].values[-1] == .0001
    assert rows[4].reasons[0] == "warmup" and rows[4].reasons[-1] == "funding_schedule_unknown"
    assert rows[4].input_provenance[7].first_event_ms == 5 * HOUR
    assert rows[5].values[0] == 0 and rows[5].values[-1] == -.001
    assert rows[6].reasons[2] == "warmup" and rows[7].values[2] is not None


@pytest.mark.parametrize("listed", [4 * HOUR, None])
def test_r02_generation_change_and_terminal_correction_preserve_sealed_history(listed):
    scope, request = authorized(bars=10)
    first = LifetimeObservation(evidence(request, 1, "initial"), "g1", 0)
    new = LifetimeObservation(evidence(request, 4 * HOUR, "new"), "g2", listed, 10 * HOUR)
    end = LifetimeObservation(evidence(request, 6 * HOUR, "deliver", available=8 * HOUR), "g2", 4 * HOUR, 7 * HOUR)
    candles = _input_rows(request, A, 10)
    due, fresh_due = 2 * HOUR - 100, 6 * HOUR - 100
    funding = [_funding(request, due, "schedule"), _funding(request, due),
               _funding(request, fresh_due, "schedule"), _funding(request, fresh_due, rate=-.002)]
    data = {CANDLES: candles, LIFETIME: [first, new, end], FUNDING: funding}
    rows = list(replay(scope, request, feed(request, data), parameters=SMALL))
    control = list(replay(scope, request, feed(request, {**data, LIFETIME: [first, new]}), parameters=SMALL))
    assert rows == [row for row in control if row.decision_ms < 8 * HOUR]
    at = {row.decision_ms: row for row in rows}
    assert 4 * HOUR not in at
    assert at[5 * HOUR].reasons[0] == "warmup" and at[6 * HOUR].values[0] == 0
    assert at[3 * HOUR].values[-1] == .0001 and at[5 * HOUR].values[-1] is None
    assert at[6 * HOUR].values[-1] == -.002


def test_r03_same_identity_candle_contradiction_is_order_independent():
    scope, request = authorized(bars=2)
    original = candle(request, 0)
    contradictory = replace(original, bar=replace(original.bar, high=1010))
    alias = replace(original, evidence=replace(original.evidence, record_id="0"))
    results = [next(replay(scope, request, feed(request, {CANDLES: rows})))
               for rows in ([alias, original, contradictory], [contradictory, original, alias])]
    assert all(row.reasons[0] == "conflicting_observation" for row in results)
    assert snapshot_bytes(results[0]) == snapshot_bytes(results[1])
    assert results[0].snapshot_sha256 == results[1].snapshot_sha256


def test_r03_version_identity_budget_is_bounded_while_exact_copies_collapse():
    scope, request = authorized(bars=2)
    original = candle(request, 0, record_id="0")
    versions = [replace(original, evidence=replace(original.evidence, record_id=str(i))) for i in range(1, 5)]
    baseline = next(replay(scope, request, feed(request, {CANDLES: [original]})))
    copies = [*versions[:3], *([original] * 12)]
    assert next(replay(scope, request, feed(request, {CANDLES: copies}))) == baseline
    over = [next(replay(scope, request, feed(request, {CANDLES: records})))
            for records in ([original, *versions], [*reversed(versions), original])]
    assert over[0] == over[1] and over[0].reasons[7] == "revision_limit_exceeded"


@pytest.mark.parametrize("ahead", [False, True])
def test_r03_same_identity_funding_schedule_cannot_choose_its_coverage(ahead):
    scope, request = authorized(bars=5)
    due = 2 * HOUR - 40
    original = _funding(request, due, "schedule", covered_until_ms=3 * HOUR)
    conflicting = replace(original, covered_until_ms=4 * HOUR)
    rate = _funding(request, due)
    comparisons = []
    for records in ([original, conflicting, rate], [conflicting, original, rate]):
        if ahead:
            engine = FeatureEngine(scope, request)
            for record in records:
                engine.ingest(FUNDING, record)
            initial = []
            for decision, _ in engine.decisions():
                _watermark(engine, max(decision, 2 * HOUR))
                initial.extend(engine.seal(decision))
            comparisons.append(initial)
        else:
            comparisons.append(list(replay(scope, request, feed(request, {FUNDING: records}))))
    assert [snapshot_bytes(row) for row in comparisons[0]] == [snapshot_bytes(row) for row in comparisons[1]]
    assert comparisons[0][0].reasons[-1] == "funding_schedule_unknown"
    assert all(row.values[-1] is None and row.reasons[-1] for row in comparisons[0][1:4])


def test_r03_same_identity_lifetime_cannot_pick_between_distinct_boundaries():
    scope, request = authorized(bars=5)
    first = LifetimeObservation(evidence(request, 1, "same"), "g1", 0)
    other = replace(first, listed_from_ms=HOUR)
    data = {CANDLES: _input_rows(request, A, 5)}
    results = [list(replay(scope, request, feed(request, {**data, LIFETIME: records}),
                           replace(CANDLE_ONLY, require_lifetime=True), SMALL))
               for records in ([first, other], [other, first])]
    assert [snapshot_bytes(row) for row in results[0]] == [snapshot_bytes(row) for row in results[1]]
    assert all(row.abstain and "lifetime_unverified" in row.required_missing for row in results[0])


def test_r03_funding_rate_and_issue_identity_conflicts_stay_local():
    scope, request = authorized(bars=4)
    due = HOUR - 10
    schedule = _funding(request, due, "schedule")
    rate = _funding(request, due)
    altered = replace(rate, rate=.002)
    issue = _funding(request, due, "special", available=2 * HOUR)
    altered_issue = replace(issue, supersedes="contradictory")
    candle_data = {CANDLES: _input_rows(request, A, 4)}
    for alternatives, decision in (([rate, altered], 0), ([issue, altered_issue], 1)):
        results = []
        for candidates in (alternatives, list(reversed(alternatives))):
            records = [schedule, *([rate] if decision else []), *candidates]
            results.append(list(replay(scope, request, feed(request, {**candle_data, FUNDING: records}))))
        assert results[0] == results[1]
        assert results[0][decision].reasons[-1] == "conflicting_observation"
        assert results[0][decision].values[7] is not None
        if decision:
            assert results[0][0].values[-1] == .0001


def test_r03_later_contradiction_of_effective_schedule_matches_batch():
    scope, request = authorized(bars=4)
    due = HOUR - 100
    first = _funding(request, due, "schedule", record_id="z")
    rate = _funding(request, due)
    update_evidence = replace(first.evidence, observed_ms=HOUR + 1, available_ms=HOUR + 1)
    contradiction = replace(first, evidence=update_evidence, covered_until_ms=3 * HOUR)
    competing = replace(first, evidence=replace(update_evidence, record_id="a"))
    records = [first, rate, competing, contradiction]
    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    incremental = FeatureEngine(scope, request)
    for record in records:
        incremental.ingest(FUNDING, record)
    for index, (decision, _) in enumerate(incremental.decisions()):
        _watermark(incremental, max(2 * HOUR, decision))
        assert incremental.seal(decision) == (batch[index],)
    assert batch[0].values[-1] == .0001
    assert batch[1].reasons[-1] == "conflicting_observation"
    assert batch[1].max_available_ms == HOUR + 1


@pytest.mark.parametrize("reverse", [False, True])
def test_r03a_pending_regular_funding_uses_the_effective_revision_cap(reverse):
    scope, request = authorized(bars=3)
    due = 2 * HOUR - 100
    available = 2 * HOUR - 30
    schedule = _funding(request, due, "schedule")
    pairs = [("a", .01), ("b", .01), ("c", .01), ("a", .02), ("b", .02)]
    if reverse:
        pairs.reverse()
    records = [schedule, *[_funding(request, due, rate=rate, record_id=identity, available=available)
                           for identity, rate in pairs]]
    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    engine = FeatureEngine(scope, request)
    for record in records:
        engine.ingest(FUNDING, record)
    incremental = []
    for decision, _ in engine.decisions():
        _watermark(engine, max(decision, 2 * HOUR))
        incremental.extend(engine.seal(decision))
    assert batch[0].reasons[-1] == "funding_schedule_unknown"
    assert batch[1].reasons[-1] == incremental[1].reasons[-1] == "conflicting_observation"
    assert batch[1].input_provenance[-1] == incremental[1].input_provenance[-1]
    assert batch[1].input_provenance[-1].max_available_ms == available
    assert [snapshot_bytes(row) for row in batch] == [snapshot_bytes(row) for row in incremental]


@pytest.mark.parametrize("kind", ["candle", "funding"])
@pytest.mark.parametrize("reverse", [False, True])
def test_r03b_equivalent_alias_preserves_the_named_revision_predecessor(kind, reverse):
    scope, request = authorized(bars=3)
    if kind == "candle":
        stream, index = CANDLES, 7
        original = candle(request, 1, record_id="real")
        replacement = candle(request, 1, record_id="tip", supersedes="real", buy=60)
        lead = []
        expected = .2
    else:
        stream, index = FUNDING, 10
        due = 2 * HOUR - 100
        original = _funding(request, due, rate=.01, record_id="real")
        replacement = _funding(request, due, rate=.02, record_id="tip", supersedes="real")
        lead = [_funding(request, due, "schedule")]
        expected = .02
    alias = replace(original, evidence=replace(original.evidence, record_id="alias"))
    alternatives = [original, alias, replacement]
    if reverse:
        alternatives.reverse()
    records = [*lead, *alternatives]
    control = list(replay(scope, request, feed(request, {stream: [*lead, original, replacement]})))
    batch = list(replay(scope, request, feed(request, {stream: records})))
    engine = FeatureEngine(scope, request)
    for record in records:
        engine.ingest(stream, record)
    incremental = []
    for decision, _ in engine.decisions():
        _watermark(engine, max(decision, 2 * HOUR))
        incremental.extend(engine.seal(decision))
    assert control[1].values[index] == pytest.approx(expected)
    assert batch[1].values[index] == pytest.approx(expected)
    assert batch[1].input_provenance[index] == control[1].input_provenance[index]
    assert [snapshot_bytes(row) for row in incremental] == [snapshot_bytes(row) for row in batch]


@pytest.mark.parametrize("overflows", [False, True])
def test_r03_funding_lookahead_shares_identity_budget_with_active_versions(overflows):
    scope, request = authorized(bars=3)
    due = HOUR - 100
    available = HOUR + 20
    original = _funding(request, due, rate=.01, record_id="real")
    aliases = [replace(original, evidence=replace(original.evidence, record_id=name))
               for name in ("alias-a", "alias-b", "alias-c")]
    replacement = _funding(request, due, rate=.02, record_id="tip", supersedes="real", available=available)
    records = [_funding(request, due, "schedule"), original, *aliases[:3 if overflows else 2], replacement]
    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    engine = FeatureEngine(scope, request)
    for record in records:
        engine.ingest(FUNDING, record)
    incremental = []
    for decision, _ in engine.decisions():
        _watermark(engine, max(decision, available))
        incremental.extend(engine.seal(decision))
    assert [snapshot_bytes(row) for row in incremental] == [snapshot_bytes(row) for row in batch]
    assert batch[0].values[-1] == .01
    assert batch[1].max_available_ms == available
    if overflows:
        assert batch[1].reasons[-1] == "revision_limit_exceeded"
    else:
        assert batch[1].values[-1] == .02 and batch[1].input_provenance[-1].sample_count == 3


def test_r03_alias_cannot_backdate_the_named_funding_predecessor():
    scope, request = authorized(bars=3)
    due = 2 * HOUR - 100
    alias = _funding(request, due, rate=.01, record_id="alias")
    tip = _funding(request, due, rate=.02, record_id="tip", supersedes="real", available=due + 20)
    late_parent = _funding(request, due, rate=.01, record_id="real", available=due + 40)
    records = [_funding(request, due, "schedule"), alias, tip, late_parent]
    rows = list(replay(scope, request, feed(request, {FUNDING: records})))
    assert rows[1].reasons[-1] == "conflicting_observation"


def test_r03_pending_revisions_cannot_restore_an_invalidated_funding_base():
    scope, request = authorized(bars=3)
    due = HOUR - 100
    known = LifetimeObservation(evidence(request, 1, "identity"), "g1", 0)
    conflict = replace(known, evidence=evidence(request, 1, "identity", available=2 * HOUR), generation="g2")
    first_schedule = _funding(request, due, "schedule")
    new_schedule = replace(first_schedule, evidence=replace(first_schedule.evidence,
                                                            observed_ms=2 * HOUR + 1, available_ms=2 * HOUR + 1))
    original = _funding(request, due, rate=.01, record_id="real")
    tip = _funding(request, due, rate=.02, record_id="tip", supersedes="real", available=2 * HOUR + 20)
    funding = [first_schedule, original, new_schedule, tip]
    lifetimes = [known, conflict]
    batch = list(replay(scope, request, feed(request, {FUNDING: funding, LIFETIME: lifetimes})))
    engine = FeatureEngine(scope, request)
    for record in funding[:2]:
        engine.ingest(FUNDING, record)
    engine.ingest(LIFETIME, known)
    _watermark(engine, HOUR)
    incremental = list(engine.seal(HOUR))
    for record in funding[2:]:
        engine.ingest(FUNDING, record)
    engine.ingest(LIFETIME, conflict)
    for decision, _ in engine.decisions():
        _watermark(engine, max(decision, 2 * HOUR + 20))
        incremental.extend(engine.seal(decision))
    assert [snapshot_bytes(row) for row in incremental] == [snapshot_bytes(row) for row in batch]
    assert batch[0].values[-1] == .01 and batch[1].values[-1] is None
    assert batch[2].reasons[-1] == "conflicting_observation"


@pytest.mark.parametrize(
    ("available_v2", "expected"),
    [(2 * HOUR + 20, (.01, .02, .03)), (HOUR + 30, (.01, .03, .03))],
    ids=["r03c-future", "r03d-eligible"],
)
def test_r03_funding_revisions_follow_each_seal_cutoff(available_v2, expected):
    scope, request = authorized(bars=3)
    due = HOUR - 100
    schedule = _funding(request, due, "schedule")
    v0 = _funding(request, due, rate=.01, record_id="v0")
    v1 = _funding(request, due, rate=.02, record_id="v1", supersedes="v0", available=HOUR + 20)
    v2 = _funding(request, due, rate=.03, record_id="v2", supersedes="v1", available=available_v2)
    records = [schedule, v0, v1, v2]
    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    engine = FeatureEngine(scope, request)
    incremental = []
    for decision, chunk in zip((HOUR, 2 * HOUR, 3 * HOUR), (records[:3], [v2], []), strict=True):
        for record in chunk:
            engine.ingest(FUNDING, record)
        _watermark(engine, decision)
        incremental.extend(engine.seal(decision))
    assert tuple(row.values[-1] for row in batch) == expected
    assert tuple(row.values[-1] for row in incremental) == expected
    assert [snapshot_bytes(row) for row in incremental] == [snapshot_bytes(row) for row in batch]


@pytest.mark.parametrize("failure", ["conflict", "overflow"])
def test_r03_revision_lineage_across_seals_is_independent_of_delivery(failure):
    scope, request = authorized(bars=5)
    due = HOUR - 100
    schedule = _funding(request, due, "schedule")
    v0 = _funding(request, due, rate=.01, record_id="v0")
    v1 = _funding(request, due, rate=.02, record_id="v1", supersedes="v0", available=HOUR + 20)
    alias = replace(v1, evidence=replace(v1.evidence, record_id="alias"))
    v2 = _funding(request, due, rate=.03, record_id="v2", supersedes="v1", available=2 * HOUR + 20)
    v3 = _funding(request, due, rate=.04, record_id="v3", supersedes="v2", available=3 * HOUR + 20)
    reason = "conflicting_observation" if failure == "conflict" else "revision_limit_exceeded"
    last_group = [replace(v2, rate=.05), v2] if failure == "conflict" else [v2, v3]
    records = [schedule, v0, v1, alias, *last_group]

    def secured(rows):
        for row in rows:
            dep = row.input_provenance[-1]
            if dep is not None:
                assert row.max_available_ms == dep.max_available_ms <= row.decision_ms
        return [snapshot_bytes(row) for row in rows]

    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    expected = secured(batch)
    assert [row.values[-1] for row in batch] == ([.01, .02, None, None, None] if failure == "conflict"
                                                   else [.01, .02, .03, None, None])
    failed_at = 2 if failure == "conflict" else 3
    assert all(row.reasons[-1] == reason for row in batch[failed_at:])
    assert batch[failed_at].max_available_ms == (failed_at * HOUR + 20)
    assert batch[1].input_provenance[-1].sample_count == 3
    if failure == "overflow":
        assert batch[2].input_provenance[-1].sample_count == 4
        assert batch[3].input_provenance[-1].sample_count == 1
    for reverse in (False, True):
        tail = last_group[::-1] if reverse and failure == "conflict" else last_group
        available = [schedule, v0, *([alias, v1] if reverse else [v1, alias]), *tail]
        assert secured(list(replay(scope, request, feed(request, {FUNDING: available})))) == expected
        for lookahead_by in ((0, 0, 0, 0, 0), (HOUR,) * 5, (HOUR, 0, HOUR, 0, 0)):
            engine = FeatureEngine(scope, request)
            incremental = []
            cursor = 0
            for (decision, _), ahead in zip(engine.decisions(), lookahead_by, strict=True):
                while cursor < len(available) and available[cursor].evidence.available_ms <= decision + ahead:
                    engine.ingest(FUNDING, available[cursor])
                    cursor += 1
                _watermark(engine, decision)
                incremental.extend(engine.seal(decision))
            assert secured(incremental) == expected


def test_r03_overflow_provenance_uses_first_combined_cap_crossing():
    scope, request = authorized(bars=3)
    due = HOUR - 100
    schedule = _funding(request, due, "schedule")
    effective = [_funding(request, due, record_id=f"base-{i}", rate=.01) for i in range(3)]
    future = [_funding(request, due, record_id=f"next-{i}", rate=.01, available=HOUR + 20 + i)
              for i in range(5)]
    records = [schedule, *effective, *future]
    batch = list(replay(scope, request, feed(request, {FUNDING: records})))
    engine = FeatureEngine(scope, request)
    for item in records:
        engine.ingest(FUNDING, item)
    incremental = []
    for decision, _ in engine.decisions():
        _watermark(engine, decision)
        incremental.extend(engine.seal(decision))
    assert batch[0].values[-1] == .01
    assert batch[1].reasons[-1] == "revision_limit_exceeded"
    assert batch[1].max_available_ms == HOUR + 21
    assert [snapshot_bytes(row) for row in incremental] == [snapshot_bytes(row) for row in batch]


def test_r03e_lifetime_conflict_invalidates_same_cutoff_funding():
    scope, request = authorized(bars=3)
    known = LifetimeObservation(evidence(request, 1, "life"), "g1", 0)
    conflict = replace(known, evidence=evidence(request, 1, "life", available=2 * HOUR), generation="g2")
    due = 2 * HOUR - 100
    funding = [_funding(request, due, "schedule"), _funding(request, due, rate=.01)]
    batch = list(replay(scope, request, feed(request, {FUNDING: funding, LIFETIME: [known, conflict]})))
    engine = FeatureEngine(scope, request)
    engine.ingest(LIFETIME, known)
    engine.ingest(LIFETIME, conflict)
    for record in funding:
        engine.ingest(FUNDING, record)
    ahead = []
    for decision, _ in engine.decisions():
        _watermark(engine, decision)
        ahead.extend(engine.seal(decision))
    for label, rows in (("historical", batch), ("one decision ahead", ahead)):
        print(label, [(row.decision_ms, row.values[-1], row.reasons[-1], row.input_provenance[-1],
                       row.max_available_ms, row.snapshot_sha256) for row in rows])
    assert [snapshot_bytes(row) for row in ahead] == [snapshot_bytes(row) for row in batch]
    assert [row.reasons[-1] for row in batch] == ["funding_schedule_unknown"] * 3
    assert all(row.input_provenance[-1] is None for row in batch)


def _r03e_incremental(scope, request, rows, lookahead, families, keys):
    engine = FeatureEngine(scope, request)
    indexes = dict.fromkeys(rows, 0)
    snapshots = []
    for index, (decision, _) in enumerate(engine.decisions()):
        for family in families:
            for key in keys:
                stream = StreamKey(key, family)
                records = rows.get(stream, [])
                while indexes.get(stream, 0) < len(records):
                    cursor = indexes[stream]
                    item = records[cursor]
                    if item.evidence.available_ms > decision + lookahead[index]:
                        break
                    engine.ingest(stream, item)
                    indexes[stream] += 1
        _watermark(engine, decision, keys)
        snapshots.extend(engine.seal(decision))
    return snapshots


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("reverse", [False, True])
def test_r03e_cutoff_boundary_clears_effective_and_staged_funding(offset, reverse):
    scope, request = authorized(A, B, bars=4)
    at = 2 * HOUR
    due = HOUR - 100
    known = LifetimeObservation(evidence(request, 1, "life"), "g1", 0)
    conflict = replace(known, evidence=evidence(request, 1, "life", available=at), generation="g2")
    oldest = _funding(request, due, rate=.01, record_id="old")
    old_schedule = _funding(request, due, "schedule", record_id="initial")
    replacement = _funding(request, due, rate=.02, record_id="tip", supersedes="new", available=at + 2)
    fresh = _funding(request, due, rate=.015, record_id="new", available=at + offset)
    alias = replace(fresh, evidence=replace(fresh.evidence, record_id="alias"))
    schedule = _funding(request, due, "schedule", record_id="fresh", available=at + 1)
    peer = StreamKey(B, "funding")
    records = [old_schedule, oldest, fresh, alias, schedule, replacement]
    if reverse:
        records.reverse()
    records.sort(key=lambda item: item.evidence.available_ms)
    rows = {FUNDING: records, LIFETIME: [known, conflict],
            peer: [_funding(request, due, "schedule", key=B), _funding(request, due, key=B, rate=.03)]}
    batch = list(replay(scope, request, feed(request, rows)))
    expected = [snapshot_bytes(row) for row in batch]
    for lookahead in ((0, 0, 0, 0), (HOUR,) * 4, (0, HOUR, 0, 0)):
        assert [snapshot_bytes(row) for row in _r03e_incremental(
            scope, request, rows, lookahead, ("funding", "lifetime"), (A, B),
        )] == expected
    a = batch[::2]
    assert a[0].values[-1] == .01
    assert a[1].values[-1] is None and a[1].max_available_ms is None
    assert a[1].reasons[-1] == "funding_schedule_unknown"
    assert a[2].max_available_ms == at + 2
    assert a[2].input_provenance[-1].sample_count == (3 if offset > 0 else 2)
    assert a[2].values[-1] == (.02 if offset > 0 else None)
    assert a[2].reasons[-1] == (None if offset > 0 else "conflicting_observation")
    assert all(row.values[-1] == .03 for row in batch[1::2])


@pytest.mark.parametrize("seed", [81, 20261224])
def test_r03e_seeded_lifetime_and_funding_differential(seed):
    rng = Random(seed)
    for _ in range(48):
        scope, request = authorized(bars=5)
        at = 2 * HOUR
        due = HOUR - 100
        first = LifetimeObservation(evidence(request, 1, "life"), "g1", 0)
        change = rng.choice(("conflict", "generation", "correction", "delivery"))
        identity = "life" if change == "conflict" else "update"
        lifetime = LifetimeObservation(evidence(request, 1, identity, available=at),
                                       "g2" if change in ("conflict", "generation") else "g1",
                                       HOUR if change in ("generation", "correction") else 0,
                                       4 * HOUR if change == "delivery" else None)
        near = at + rng.choice((-1, 0, 1))
        settle = 3 * HOUR - 100
        prior = _funding(request, due, rate=.01, record_id="old")
        tip = _funding(request, due, rate=.02, record_id="tip", supersedes="old", available=near)
        funding = [_funding(request, due, "schedule"), prior, tip,
                   replace(tip, evidence=replace(tip.evidence, record_id="alias")),
                   _funding(request, settle, "schedule"), _funding(request, settle, rate=.03)]
        rng.shuffle(funding)
        funding.sort(key=lambda item: item.evidence.available_ms)
        rows = {FUNDING: funding, LIFETIME: [first, lifetime]}
        batch = [snapshot_bytes(row) for row in replay(scope, request, feed(request, rows))]
        for lookahead in ((0,) * 5, (HOUR,) * 5, tuple(rng.choice((0, HOUR)) for _ in range(5))):
            order = rng.choice((("funding", "lifetime"), ("lifetime", "funding")))
            assert [snapshot_bytes(row) for row in _r03e_incremental(
                scope, request, rows, lookahead, order, (A,),
            )] == batch


def test_r03e_third_simultaneously_pending_settlement_fails_only_its_stream():
    scope, request = authorized(A, B, bars=3)
    keys = (A, B)
    control = StreamKey(B, "funding")
    due = HOUR - 100
    funded = [_funding(request, due, "schedule", key=B), _funding(request, due, key=B, rate=.04)]
    pending = [_funding(request, HOUR + offset, "schedule") for offset in (10, 20, 30)]
    for num in (2, 3):
        engine = FeatureEngine(scope, request)
        for item in funded:
            engine.ingest(control, item)
        for item in pending[:num]:
            engine.ingest(FUNDING, item)
        _watermark(engine, HOUR, keys)
        first, peer = engine.seal(HOUR)
        assert peer.values[-1] == .04
        assert first.reasons[-1] == ("input_stream_failed" if num == 3 else "funding_schedule_unknown")
        assert engine.notices["input_buffer_limit"] == (num == 3)
    chronological = list(replay(scope, request, feed(request, {FUNDING: pending, control: funded})))
    assert all(row.reasons[-1] != "input_stream_failed" for row in chronological)


def test_r03f_repeated_schedule_contradiction_uses_the_first_proven_witness():
    scope, request = authorized(bars=4)
    due = HOUR - 100
    base = _funding(request, due, "schedule", record_id="s", covered_until_ms=4 * HOUR)
    rate = _funding(request, due, rate=.01, record_id="v")
    contradiction = _funding(request, due, "schedule", record_id="s", covered_until_ms=3 * HOUR,
                             available=HOUR + 1)
    repeat = replace(contradiction, evidence=replace(contradiction.evidence, available_ms=2 * HOUR))
    records = {FUNDING: [base, rate, contradiction, repeat]}
    batch = list(replay(scope, request, feed(request, records)))
    incremental = [
        _r03e_incremental(scope, request, records, lookahead, ("funding",), (A,))
        for lookahead in ((0,) * 4, (HOUR,) * 4, (HOUR, 0, HOUR, 0))
    ]
    for label, rows in zip(("historical", "zero", "full", "mixed"), [batch, *incremental], strict=True):
        row = rows[1]
        print(label, row.values[-1], row.reasons[-1], row.input_provenance[-1],
              row.max_available_ms, row.snapshot_sha256)
    expected = [snapshot_bytes(row) for row in batch]
    assert all([snapshot_bytes(row) for row in rows] == expected for rows in incremental)
    assert batch[0].values[-1] == .01
    assert batch[1].reasons[-1] == "conflicting_observation"
    assert batch[1].input_provenance[-1].sample_count == 2
    assert batch[1].max_available_ms == HOUR + 1


@pytest.mark.parametrize("kind", ["schedule", "conflict", "special"])
def test_r03f_same_identity_reduction_matches_partitioned_evidence(kind):
    _, request = authorized(bars=5)
    due = HOUR - 100
    schedule_fields = {"covered_until_ms": 5 * HOUR} if kind == "schedule" else {}
    primary = _funding(request, due, kind, record_id="proof", **schedule_fields)
    # Distinct normalized payloads for the same identity. References can differ
    # without changing the payload.
    distinct = _funding(request, due, kind, record_id="proof", supersedes="second",
                        available=HOUR, **schedule_fields)
    witness = replace(distinct, evidence=replace(distinct.evidence, availability_ref="a"))
    equivalent = replace(distinct, evidence=replace(distinct.evidence, availability_ref="z"))
    later = replace(witness, evidence=replace(witness.evidence, available_ms=HOUR + 1))
    another = replace(later, supersedes="third")

    def reduce_records(records):
        summary = ()
        for record in records:
            summary = funding_attestation(summary, record)
        return summary

    for ordered in permutations((primary, witness, equivalent, later, another)):
        assert reduce_records((*ordered, witness)) == (primary, witness)
        for cut in range(len(ordered) + 1):
            assert reduce_records((*reduce_records(ordered[:cut]), *reduce_records(ordered[cut:]))) == (primary, witness)


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("kind", ["schedule", "conflict", "special"])
def test_r03f_provenance_changes_at_the_first_eligible_cutoff(offset, kind):
    scope, request = authorized(A, B, bars=4)
    due = HOUR - 100
    at = 2 * HOUR
    schedule = _funding(request, due, "schedule", covered_until_ms=5 * HOUR)
    rate = _funding(request, due, rate=.01)
    primary = schedule if kind == "schedule" else _funding(request, due, kind, available=HOUR + 1)
    witness = replace(primary, supersedes="different",
                      evidence=replace(primary.evidence, available_ms=at + offset, availability_ref="witness"))
    duplicate = replace(witness, evidence=replace(witness.evidence, available_ms=3 * HOUR))
    base = [schedule, rate] if kind == "schedule" else [schedule, rate, primary]
    peer = StreamKey(B, "funding")
    rows = {FUNDING: [*base, witness, duplicate],
            peer: [_funding(request, due, "schedule", key=B), _funding(request, due, key=B, rate=.035)]}
    batch = list(replay(scope, request, feed(request, rows)))
    expected = [snapshot_bytes(row) for row in batch]
    for lookahead in ((0,) * 4, (HOUR,) * 4, (HOUR, 0, HOUR, 0)):
        actual = _r03e_incremental(scope, request, rows, lookahead, ("funding",), (A, B))
        assert [snapshot_bytes(row) for row in actual] == expected
    conflict = batch[2 if offset <= 0 else 4]
    assert conflict.reasons[-1] == "conflicting_observation"
    dep = conflict.input_provenance[-1]
    assert dep.sample_count == (2 if kind == "schedule" else 3)
    assert (dep.first_event_ms, dep.last_event_ms) == (due - 1, due - 1 if kind == "schedule" else due)
    assert dep.max_available_ms == at + offset
    assert batch[6].input_provenance[-1] == dep
    assert all(row.values[-1] == .035 for row in batch[1::2])


@pytest.mark.parametrize("seed", [321, 20261226])
def test_r03f_seeded_attestation_revision_and_lifetime_delivery(seed):
    rng = Random(seed)
    for _ in range(72):
        scope, request = authorized(bars=5)
        due, cutoff = HOUR - 100, 2 * HOUR
        known = LifetimeObservation(evidence(request, 1, "life"), "g1", 0)
        lifetime = rng.choice(("stable", "conflict", "generation", "correction"))
        lifetimes = [known]
        if lifetime != "stable":
            identity = "life" if lifetime == "conflict" else "update"
            lifetimes.append(LifetimeObservation(
                evidence(request, 1, identity, available=cutoff),
                "g1" if lifetime == "correction" else "g2",
                0 if lifetime == "conflict" else HOUR,
            ))
        schedule = _funding(request, due, "schedule", record_id="schedule", covered_until_ms=5 * HOUR)
        primary_rate = _funding(request, due, rate=.01, record_id="old")
        revision = _funding(request, due, rate=.02, record_id="tip", supersedes="old", available=HOUR + 5)
        alias = replace(revision, evidence=replace(revision.evidence, record_id="alias"))
        kind = rng.choice(("schedule", "conflict", "special"))
        first = schedule if kind == "schedule" else _funding(request, due, kind, available=HOUR + 10)
        when = cutoff + rng.choice((-1, 0, 1))
        witness = replace(first, supersedes="witness", evidence=replace(first.evidence, available_ms=when))
        copy = replace(witness, evidence=replace(witness.evidence, available_ms=when + rng.choice((0, 2, HOUR))))
        another = replace(copy, supersedes="other",
                          evidence=replace(copy.evidence, availability_ref="a-second-reference"))
        fresh_due = 4 * HOUR - 100
        funding = [schedule, primary_rate, revision, alias, first, witness, copy, another,
                   _funding(request, fresh_due, "schedule"), _funding(request, fresh_due, rate=.03)]
        rng.shuffle(funding)
        funding.sort(key=lambda row: row.evidence.available_ms)
        rows = {FUNDING: funding, LIFETIME: lifetimes}
        outputs = list(replay(scope, request, feed(request, rows)))
        expected = [snapshot_bytes(row) for row in outputs]
        prefix = {stream: [row for row in items if row.evidence.available_ms <= cutoff]
                  for stream, items in rows.items()}
        sealed_prefix = [snapshot_bytes(row) for row in replay(scope, request, feed(request, prefix))
                         if row.decision_ms <= cutoff]
        assert sealed_prefix == [snapshot_bytes(row) for row in outputs if row.decision_ms <= cutoff]
        for lookahead in ((0,) * 5, (HOUR,) * 5, tuple(rng.choice((0, HOUR)) for _ in range(5))):
            order = rng.choice((("funding", "lifetime"), ("lifetime", "funding")))
            output = _r03e_incremental(scope, request, rows, lookahead, order, (A,))
            assert [snapshot_bytes(row) for row in output] == expected, (seed, kind, lifetime, when, lookahead)


def test_r03f_repeated_contradictions_do_not_grow_pending_or_effective_state():
    scope, request = authorized(bars=2)
    engine = FeatureEngine(scope, request)
    due = HOUR - 100
    primary = _funding(request, due, "schedule", covered_until_ms=3 * HOUR)
    engine.ingest(FUNDING, primary)
    engine.ingest(FUNDING, _funding(request, due, rate=.01))
    for index in range(256):
        stamp = HOUR + 1 + index
        item = replace(primary, covered_until_ms=2 * HOUR + index,
                       evidence=replace(primary.evidence, available_ms=stamp))
        engine.ingest(FUNDING, item)
        assert len(engine._markets[A].funding_updates) <= 2
    _watermark(engine, HOUR)
    assert engine.seal(HOUR)[0].values[-1] == .01
    _watermark(engine, HOUR * 2)
    final, = engine.seal(HOUR * 2)
    assert not engine._markets[A].funding_updates
    assert len(engine._markets[A].funding.due[due].schedule) == 2
    assert final.input_provenance[-1].sample_count == 2
    assert final.max_available_ms == HOUR + 1


def test_r04_funding_commitment_includes_predecessor_and_schedule():
    scope, request = authorized(bars=3)
    due = HOUR - 300
    schedule = _funding(request, due, "schedule")
    old = _funding(request, due, record_id="old", rate=.001, available=due + 20)
    selected = _funding(request, due, record_id="tip", rate=.002, available=due + 70, supersedes="old")
    altered = replace(old, rate=-.003)
    first, second = (next(replay(scope, request, feed(request, {FUNDING: [schedule, revision, selected]})))
                     for revision in (old, altered))
    assert first.values[-1] == second.values[-1] == .002
    assert first.snapshot_sha256 != second.snapshot_sha256
    one, two = first.input_provenance[-1], second.input_provenance[-1]
    assert one.commitment != two.commitment
    assert one[:-1] == two[:-1] == ("funding", request.source, due - 1, due, 3, due + 70)
    assert first.max_available_ms == second.max_available_ms == due + 70


@pytest.mark.parametrize("damage", [
    "short_values", "long_reasons", "short_dependencies", "null_without_reason", "finite_with_reason",
    "nonfinite", "unknown_feature", "duplicate_required", "omit_required", "valid_required",
    "future_dependency", "understated_maximum", "future_eligibility", "foreign_mask", "invalid_quality_flags",
])
def test_r05_malformed_snapshots_fail_with_typed_rejection(damage):
    scope, request = authorized(bars=5)
    known = LifetimeObservation(evidence(request, 1, "lifetime"), "g1", 0)
    first, *_ = replay(scope, request, feed(request, {CANDLES: _input_rows(request, A, 5), LIFETIME: [known]}))
    expected = snapshot_bytes(first)
    if damage == "short_values":
        changed = replace(first, values=first.values[:-1])
    elif damage == "long_reasons":
        changed = replace(first, reasons=(*first.reasons, None))
    elif damage == "short_dependencies":
        changed = replace(first, input_provenance=first.input_provenance[:-1])
    elif damage == "null_without_reason":
        changed = replace(first, reasons=(None, *first.reasons[1:]))
    elif damage in ("finite_with_reason", "nonfinite"):
        changed = replace(first, values=(0. if damage == "finite_with_reason" else float("inf"), *first.values[1:]))
    elif damage in ("unknown_feature", "duplicate_required", "omit_required", "valid_required"):
        illegal = {
            "unknown_feature": (*first.required_missing, "invented.v1"),
            "duplicate_required": (*first.required_missing, first.required_missing[0]),
            "omit_required": first.required_missing[1:],
            "valid_required": (*first.required_missing, "taker_buy_imbalance.v1"),
        }
        changed = replace(first, required_missing=illegal[damage])
    elif damage == "future_dependency":
        future = first.input_provenance[0]._replace(max_available_ms=first.decision_ms + 1)
        changed = replace(first, input_provenance=(future, *first.input_provenance[1:]))
    elif damage == "future_eligibility":
        future = first.eligibility_provenance._replace(max_available_ms=first.decision_ms + 1)
        changed = replace(first, eligibility_provenance=future)
    elif damage == "foreign_mask":
        changed = replace(first, bound_manifest=replace(first.bound_manifest, profile=FUNDING_DEPENDENT))
    elif damage == "invalid_quality_flags":
        changed = replace(first, quality_flags=("lifetime_unverified",))
    else:
        changed = replace(first, max_available_ms=1)
    with pytest.raises(FeatureSnapshotRejected):
        snapshot_bytes(changed)
    assert snapshot_bytes(first) == expected


def test_r05_valid_candle_snapshot_keeps_frozen_serialized_digest():
    scope, request = authorized(bars=28)
    rows = list(replay(scope, request, feed(request, {CANDLES: [candle(request, i) for i in range(28)]})))
    # Captured from the exact prior PR revision 681da558f6b96c26fae24516770aee666f9eea52.
    assert rows[-1].snapshot_sha256 == "31acd48de602d1f44dc9386e15d9fc56a792b886c590871f0056b6a87ecdb99f"
