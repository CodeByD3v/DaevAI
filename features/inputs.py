"""Authorization, available-time ordering and bounded revision selection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Dependency,
    Family,
    FeatureSnapshotRejected,
    FundingObservation,
    MarketKey,
    ReadWindow,
    ResearchRequest,
    StreamKey,
)
from features.indicators import Metric
from features.manifest import evidence_commitment, finite_field, scope_sha256
from features.registry import KEY_CAP, REVISION_CAP, TIMEFRAMES, FeatureProfile

FAMILIES: tuple[Family, ...] = ("candle", "funding", "lifetime")
EVIDENCE_CLASSES = ("synthetic", "qualified_development", "exploratory_development")
Revision = TypeVar("Revision", CandleObservation, FundingObservation)


def market_order(key: MarketKey) -> tuple[bytes, int, bytes]:
    return key.symbol.encode(), TIMEFRAMES[key.timeframe], key.timeframe.encode()


def first_decision(time_ms: int, width: int, lag: int) -> int:
    return -((lag - time_ms) // width) * width + lag


def admit(scope: DatasetScope, request: ResearchRequest, profile: FeatureProfile) -> dict[StreamKey, ReadWindow]:
    identity = scope_sha256(scope)
    if ((request.scope_sha256, request.network, request.source, request.purpose)
            != (identity, scope.network, scope.source, scope.evidence_class)
            or request.purpose not in EVIDENCE_CLASSES or scope.network not in ("mainnet", "testnet")
            or not all((scope.dataset_id, scope.authorization_id, scope.venue, scope.source, scope.provenance_policy))):
        raise FeatureSnapshotRejected("unauthorized_scope")
    markets = set(request.markets)
    if (not markets or len(markets) != len(request.markets) or len(markets) > KEY_CAP
            or not markets.issubset(scope.markets)
            or any(not key.symbol or key.timeframe not in TIMEFRAMES for key in markets)):
        raise FeatureSnapshotRejected("unauthorized_markets")
    stamps = (scope.start_ms, scope.end_ms, request.start_ms, request.end_ms,
              request.warmup_start_ms, request.funding_start_ms)
    if (any(type(ts) is not int or ts < 0 for ts in stamps)
            or not scope.start_ms <= request.warmup_start_ms <= request.start_ms < request.end_ms <= scope.end_ms
            or not scope.start_ms <= request.funding_start_ms <= request.start_ms):
        raise FeatureSnapshotRejected("unauthorized_read_window")
    if request.purpose != "synthetic" and not profile.timing_evidence_ref:
        raise FeatureSnapshotRejected("unregistered_decision_timing")
    windows = {}
    lag = profile.decision_lag_ms
    for key in sorted(markets, key=market_order):
        width = TIMEFRAMES[key.timeframe]
        if lag >= width:
            raise FeatureSnapshotRejected("invalid_decision_lag")
        first = first_decision(request.warmup_start_ms, width, lag)
        for family in FAMILIES:
            stream = StreamKey(key, family)
            start = (
                first - width - lag if family == "candle"
                else min(request.warmup_start_ms, request.funding_start_ms)
            )
            if start < scope.start_ms or any(
                start < right and left < request.end_ms for left, right in scope.protected_intervals
            ):
                raise FeatureSnapshotRejected("unauthorized_read_window")
            windows[stream] = ReadWindow(stream, start, request.end_ms)
    return windows


def authorize_source(inputs: ApprovedInputs, request: ResearchRequest) -> None:
    if (inputs.scope_sha256, inputs.network, inputs.source, inputs.purpose) != (
        request.scope_sha256, request.network, request.source, request.purpose,
    ):
        raise FeatureSnapshotRejected("source_binding_mismatch")


@dataclass(slots=True)
class Versions(Generic[Revision]):
    """Resolve at most four distinct versions of a routed identity."""

    candidates: dict[tuple[object, ...], Revision] = field(default_factory=dict)
    overflow: bool = False
    conflict: bool = False
    failure_available_ms: int | None = None

    def add(self, record: Revision, payload: tuple[object, ...]) -> None:
        if self.overflow:
            return
        record_id = record.evidence.record_id
        if any(old.evidence.record_id == record_id and key != payload for key, old in self.candidates.items()):
            self.conflict = True
            self.failure_available_ms = record.evidence.available_ms
            return
        existing = self.candidates.get(payload)
        if existing is not None:
            assert record.evidence.available_ms is not None and existing.evidence.available_ms is not None
            if (record.evidence.available_ms, record_id) < (existing.evidence.available_ms, existing.evidence.record_id):
                self.candidates[payload] = record
            return
        if len(self.candidates) == REVISION_CAP:
            self.failure_available_ms = record.evidence.available_ms
            self.candidates.clear()
            self.overflow = True
            return
        self.candidates[payload] = record

    def select(self) -> tuple[Revision | None, str | None]:
        if self.overflow:
            return None, "revision_limit_exceeded"
        if self.conflict:
            return None, "conflicting_observation"
        if not self.candidates:
            return None, None
        if len(self.candidates) == 1:
            item = next(iter(self.candidates.values()))
            return (item, None) if item.supersedes is None else (None, "conflicting_observation")
        by_id = {item.evidence.record_id: item for item in self.candidates.values()}
        previous = {}
        for key, item in by_id.items():
            if item.supersedes is None:
                continue
            parent = item.supersedes
            if parent == key or parent not in by_id:
                return None, "conflicting_observation"
            old = by_id[parent]
            assert item.evidence.available_ms is not None and old.evidence.available_ms is not None
            if old.evidence.available_ms > item.evidence.available_ms:
                return None, "conflicting_observation"
            previous[key] = parent
        heads = by_id.keys() - previous.values()
        if len(heads) != 1:
            return None, "conflicting_observation"
        head = next(iter(heads))
        cursor = head
        count = 1
        while cursor in previous and count <= len(self.candidates):
            cursor = previous[cursor]
            count += 1
        if count != len(self.candidates):
            return None, "conflicting_observation"
        return by_id[head], None


def record_order(record: FundingObservation) -> tuple[int, str]:
    assert record.evidence.available_ms is not None
    return record.evidence.available_ms, record.evidence.record_id


def funding_payload(record: FundingObservation) -> tuple[object, ...]:
    return (record.due_ms, record.kind, finite_field(record.rate), record.source_kind, record.supersedes,
            record.covered_until_ms)


@dataclass(slots=True)
class _Due:
    schedule: FundingObservation | None = None
    versions: Versions[FundingObservation] = field(default_factory=Versions)
    conflict: FundingObservation | None = None
    special: FundingObservation | None = None


class FundingState:
    """As-of schedule and rate evidence for the current and next due key."""

    def __init__(self) -> None:
        self.due: dict[int, _Due] = {}
        self.latest_due: int | None = None
        self.cached: tuple[Metric, Dependency | None] = (Metric(None, "funding_schedule_unknown"), None)
        self.dirty = True
        self.expired = False
        self.next_cutoff: int | None = None

    def advance(self, decision: int) -> None:
        if not self.due:
            return
        due = max((key for key, state in self.due.items() if key <= decision and state.schedule), default=None)
        if due is not None and due != self.latest_due:
            self.latest_due = due
            self.dirty = True
            self.due = {key: state for key, state in self.due.items() if key >= due}
        if self.latest_due is not None:
            schedule = self.due[self.latest_due].schedule
            assert schedule is not None and schedule.covered_until_ms is not None
            expired = decision >= schedule.covered_until_ms
            self.dirty |= expired != self.expired
            self.expired = expired

    def add(self, record: FundingObservation, decision: int) -> bool:
        if record.source_kind != "regular_settlement":
            return True
        self.advance(decision)
        if self.latest_due is not None and record.due_ms < self.latest_due:
            return True
        if record.due_ms not in self.due:
            if len(self.due) >= 2:
                return False
            self.due[record.due_ms] = _Due()
        state = self.due[record.due_ms]
        if record.kind == "regular":
            state.versions.add(record, funding_payload(record))
        else:
            prior = getattr(state, record.kind)
            if prior is None or record_order(record) < record_order(prior):
                setattr(state, record.kind, record)
        self.dirty = True
        self.advance(decision)
        return True

    def expire_generation(self, first_due_ms: int) -> None:
        self.due = {due: item for due, item in self.due.items() if due >= first_due_ms}
        if self.latest_due is not None and self.latest_due < first_due_ms:
            self.latest_due = None
        self.dirty = True

    def overflow(self, due: int, available: int) -> bool:
        self.advance(available)
        if self.latest_due is not None and due < self.latest_due:
            return True
        if due not in self.due:
            if len(self.due) >= 2:
                return False
            self.due[due] = _Due()
        versions = self.due[due].versions
        versions.candidates.clear()
        versions.overflow = True
        versions.failure_available_ms = available
        self.dirty = True
        return True

    def metric(self, decision: int) -> tuple[Metric, Dependency | None]:
        if not self.dirty and (self.next_cutoff is None or decision < self.next_cutoff):
            return self.cached
        self.advance(decision)
        if self.dirty:
            self.cached = self._compute()
            self.dirty = False
        boundaries = [due for due, state in self.due.items() if state.schedule is not None and due > decision]
        if self.latest_due is not None:
            schedule = self.due[self.latest_due].schedule
            assert schedule is not None and schedule.covered_until_ms is not None
            if schedule.covered_until_ms > decision:
                boundaries.append(schedule.covered_until_ms)
        self.next_cutoff = min(boundaries, default=None)
        return self.cached

    def _compute(self) -> tuple[Metric, Dependency | None]:
        if self.latest_due is None:
            return Metric(None, "funding_schedule_unknown"), None
        state = self.due[self.latest_due]
        assert state.schedule is not None
        rate, reason = state.versions.select()
        evidence = [state.schedule]
        issue = state.conflict or state.special
        if self.expired:
            metric = Metric(None, "funding_schedule_unknown")
        elif issue is not None:
            evidence.append(issue)
            metric = Metric(None, "funding_conflict" if state.conflict is not None else "funding_special")
        elif reason is not None:
            evidence.extend(state.versions.candidates.values())
            metric = Metric(None, reason)
        elif rate is None:
            metric = Metric(None, "missing_funding_settlement")
        else:
            evidence.append(rate)
            value = finite_field(rate.rate)
            metric = Metric(value, None if value is not None else "invalid_funding_rate")
        chain = ""
        first = last = state.schedule.evidence.event_ms
        maximum = 0
        for record in sorted(evidence, key=record_order):
            chain = evidence_commitment(chain, record, funding_payload(record))
            first = min(first, record.evidence.event_ms)
            last = max(last, record.evidence.event_ms)
            assert record.evidence.available_ms is not None
            maximum = max(maximum, record.evidence.available_ms)
        if reason is not None and state.versions.failure_available_ms is not None:
            maximum = max(maximum, state.versions.failure_available_ms)
        return metric, Dependency("funding", state.schedule.evidence.source, first, last, len(evidence), maximum, chain)
