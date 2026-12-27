"""Authorization, available-time ordering and bounded revision selection."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Generic, TypeVar

from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Dependency,
    Evidence,
    Family,
    FeatureSnapshotRejected,
    FundingObservation,
    MarketKey,
    Observation,
    ReadWindow,
    ResearchRequest,
    StreamKey,
)
from features.indicators import Metric
from features.manifest import (
    canonical_bytes,
    evidence_commitment,
    finite_field,
    scope_sha256,
)
from features.registry import KEY_CAP, REVISION_CAP, TIMEFRAMES, FeatureProfile

FAMILIES: tuple[Family, ...] = ("candle", "funding", "lifetime")
EVIDENCE_CLASSES = ("synthetic", "qualified_development", "exploratory_development")
Revision = TypeVar("Revision", CandleObservation, FundingObservation)
Payload = tuple[object, ...]


def market_order(key: MarketKey) -> tuple[bytes, int, bytes]:
    return key.symbol.encode(), TIMEFRAMES[key.timeframe], key.timeframe.encode()


def first_decision(time_ms: int, width: int, lag: int) -> int:
    return -((lag - time_ms) // width) * width + lag


def admit(scope: DatasetScope, request: ResearchRequest, profile: FeatureProfile, *,
          prospective: bool = False) -> dict[StreamKey, ReadWindow]:
    identity = scope_sha256(scope)
    if ((request.scope_sha256, request.network, request.source, request.purpose)
            != (identity, scope.network, scope.source, scope.evidence_class)
            or (request.purpose not in EVIDENCE_CLASSES and not (prospective and request.purpose == "qualified_prospective"))
            or scope.network not in ("mainnet", "testnet")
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
        last_close = first_decision(request.end_ms, width, lag) - lag - width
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
            end = max(start, last_close) if family == "candle" else request.end_ms
            windows[stream] = ReadWindow(stream, start, end)
    return windows


def authorize_source(inputs: ApprovedInputs, request: ResearchRequest) -> None:
    if (inputs.scope_sha256, inputs.network, inputs.source, inputs.purpose) != (
        request.scope_sha256, request.network, request.source, request.purpose,
    ):
        raise FeatureSnapshotRejected("source_binding_mismatch")


@dataclass(slots=True)
class Versions(Generic[Revision]):
    """Resolve bounded distinct version identities and collapse equivalent payloads."""

    candidates: dict[Payload, Revision] = field(default_factory=dict)
    identities: dict[str, tuple[Payload, Evidence]] = field(default_factory=dict)
    overflow: bool = False
    conflict: bool = False
    failure_available_ms: int | None = None

    def add(self, record: Revision, payload: Payload, *, keep_prefix: bool = False) -> None:
        if self.overflow:
            return
        record_id = record.evidence.record_id
        known = self.identities.get(record_id)
        if ((known is None and len(self.identities) == REVISION_CAP)
                or (payload not in self.candidates and len(self.candidates) == REVISION_CAP)):
            self.mark_overflow(record.evidence.available_ms, keep_prefix=keep_prefix)
            return
        if known is None:
            self.identities[record_id] = payload, record.evidence
        elif known[0] != payload:
            self._mark_conflict(record.evidence.available_ms)
        elif evidence_order(record.evidence) < evidence_order(known[1]):
            self.identities[record_id] = payload, record.evidence
        existing = self.candidates.get(payload)
        if existing is None or proof_order(record) < proof_order(existing):
            self.candidates[payload] = record

    def _mark_conflict(self, available: int | None) -> None:
        assert available is not None
        if self.failure_available_ms is None or available < self.failure_available_ms:
            self.failure_available_ms = available
        self.conflict = True

    def mark_overflow(self, available: int | None, *, keep_prefix: bool = False) -> None:
        self.failure_available_ms = available
        if not keep_prefix:
            self.candidates.clear()
            self.identities.clear()
        self.overflow = True

    def apply_pending(self, pending: Versions[Revision]) -> None:
        """Fold the compact chronological proofs into the state effective at this seal."""
        if self.overflow:
            return
        proofs = [(payload, item) for payload, item in pending.candidates.items()]
        for payload, evidence in pending.identities.values():
            item = pending.candidates[payload]
            if item.evidence != evidence:
                proofs.append((payload, replace(item, evidence=evidence)))
        for payload, item in sorted(proofs, key=lambda pair: proof_order(pair[1])):
            self.add(item, payload)
        if not self.overflow:
            if pending.overflow:
                self.mark_overflow(pending.failure_available_ms)
            elif pending.conflict:
                self._mark_conflict(pending.failure_available_ms)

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
        previous: dict[Payload, Payload] = {}
        for key, item in self.candidates.items():
            if item.supersedes is None:
                continue
            parent = self.identities.get(item.supersedes)
            if parent is None or parent[0] == key:
                return None, "conflicting_observation"
            parent_payload, proof = parent
            assert item.evidence.available_ms is not None and proof.available_ms is not None
            if proof.available_ms > item.evidence.available_ms:
                return None, "conflicting_observation"
            previous[key] = parent_payload
        heads = self.candidates.keys() - previous.values()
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
        return self.candidates[head], None

    def selected_evidence(self) -> list[Revision]:
        """For a valid chain, commit to each explicitly named predecessor's proof."""
        if len(self.candidates) <= 1:
            return list(self.candidates.values())
        predecessors = dict(self.identities[item.supersedes] for item in self.candidates.values()
                            if item.supersedes is not None)
        return [replace(item, evidence=predecessors[key]) if key in predecessors else item
                for key, item in self.candidates.items()]


def record_order(record: Observation) -> tuple[int, str]:
    assert record.evidence.available_ms is not None
    return record.evidence.available_ms, record.evidence.record_id


def proof_order(record: Observation) -> tuple[int, str, int, int, str]:
    return evidence_order(record.evidence)


def evidence_order(evidence: Evidence) -> tuple[int, str, int, int, str]:
    assert evidence.available_ms is not None and evidence.observed_ms is not None
    assert evidence.availability_ref is not None
    return (evidence.available_ms, evidence.record_id, evidence.event_ms, evidence.observed_ms,
            evidence.availability_ref)


def funding_payload(record: FundingObservation) -> tuple[object, ...]:
    return (record.due_ms, record.kind, finite_field(record.rate), record.source_kind, record.supersedes,
            record.covered_until_ms)


def funding_proof_order(record: FundingObservation) -> tuple[tuple[int, str, int, int, str], bytes]:
    return proof_order(record), canonical_bytes(funding_payload(record))


def funding_attestation(
    previous: tuple[FundingObservation, ...], record: FundingObservation,
) -> tuple[FundingObservation, ...]:
    """Retain the earliest proof and earliest distinct payload for the winning ID.

    The first proof for each payload determines when it could affect a seal.
    Later copies add no evidence. For one identity, the two lowest distinct
    payload representatives suffice to reduce any union of eligible summaries.
    A staged caller retains possible winning identities separately.
    """
    if not previous:
        return (record,)
    selected = previous[0]
    if selected.evidence.record_id != record.evidence.record_id:
        return (record,) if record_order(record) < record_order(selected) else previous
    if len(previous) == 1 and funding_payload(selected) == funding_payload(record):
        return (min(selected, record, key=proof_order),)
    ordered = sorted((*previous, record), key=funding_proof_order)
    chosen = ordered[0]
    payload = funding_payload(chosen)
    for candidate in ordered[1:]:
        if funding_payload(candidate) != payload:
            return chosen, candidate
    return (chosen,)


@dataclass(slots=True)
class _Due:
    schedule: tuple[FundingObservation, ...] = ()
    versions: Versions[FundingObservation] = field(default_factory=Versions)
    conflict: tuple[FundingObservation, ...] = ()
    special: tuple[FundingObservation, ...] = ()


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
            schedule = self.due[self.latest_due].schedule[0]
            assert schedule.covered_until_ms is not None
            expired = decision >= schedule.covered_until_ms
            self.dirty |= expired != self.expired
            self.expired = expired

    def _prepare_due(self, due: int, decision: int) -> bool:
        self.advance(decision)
        if self.latest_due is not None and due < self.latest_due:
            return True
        if due not in self.due:
            if len(self.due) >= 2:
                return False
            self.due[due] = _Due()
        return True

    def add(self, record: FundingObservation, decision: int) -> bool:
        if not self._prepare_due(record.due_ms, decision):
            return False
        state = self.due.get(record.due_ms)
        if state is None:
            return True
        if record.kind == "regular":
            state.versions.add(record, funding_payload(record))
        else:
            setattr(state, record.kind, funding_attestation(getattr(state, record.kind), record))
            if record.kind == "schedule":
                self.advance(decision)
        self.dirty = True
        return True

    def selected_attestation_id(self, record: FundingObservation) -> str | None:
        state = self.due.get(record.due_ms)
        selected = getattr(state, record.kind, ()) if state is not None else ()
        return selected[0].evidence.record_id if selected else None

    def restrict_lifetime(self, first_due_ms: int, end_ms: int | None) -> None:
        expired = tuple(due for due in self.due if due < first_due_ms or (end_ms is not None and due >= end_ms))
        if expired:
            for due in expired:
                del self.due[due]
            if self.latest_due not in self.due:
                self.latest_due = None
            self.dirty = True

    def apply_versions(self, due: int, available: int, versions: Versions[FundingObservation]) -> bool:
        if not self._prepare_due(due, available):
            return False
        state = self.due.get(due)
        if state is not None:
            state.versions.apply_pending(versions)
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
            schedule = self.due[self.latest_due].schedule[0]
            assert schedule.covered_until_ms is not None
            if schedule.covered_until_ms > decision:
                boundaries.append(schedule.covered_until_ms)
        self.next_cutoff = min(boundaries, default=None)
        return self.cached

    def _compute(self) -> tuple[Metric, Dependency | None]:
        if self.latest_due is None:
            return Metric(None, "funding_schedule_unknown"), None
        state = self.due[self.latest_due]
        schedule = state.schedule[0]
        rate, reason = state.versions.select()
        evidence = list(state.schedule)
        issue = state.conflict or state.special
        selected_versions = False
        if len(state.schedule) > 1:
            metric = Metric(None, "conflicting_observation")
        elif self.expired:
            metric = Metric(None, "funding_schedule_unknown")
        elif issue:
            evidence.extend(issue)
            metric = Metric(None, "conflicting_observation" if len(issue) > 1 else
                            "funding_conflict" if state.conflict else "funding_special")
        elif reason is not None:
            selected_versions = True
            evidence.extend(state.versions.candidates.values())
            metric = Metric(None, reason)
        elif rate is None:
            metric = Metric(None, "missing_funding_settlement")
        else:
            evidence.extend(state.versions.selected_evidence())
            value = finite_field(rate.rate)
            metric = Metric(value, None if value is not None else "invalid_funding_rate")
        chain = ""
        first = last = schedule.evidence.event_ms
        maximum = 0
        for record in sorted(evidence, key=funding_proof_order):
            chain = evidence_commitment(chain, record, funding_payload(record))
            first = min(first, record.evidence.event_ms)
            last = max(last, record.evidence.event_ms)
            assert record.evidence.available_ms is not None
            maximum = max(maximum, record.evidence.available_ms)
        if selected_versions and state.versions.failure_available_ms is not None:
            maximum = max(maximum, state.versions.failure_available_ms)
        return metric, Dependency("funding", schedule.evidence.source, first, last, len(evidence), maximum, chain)
