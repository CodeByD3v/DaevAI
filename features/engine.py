"""The shared incremental state machine and its historical iterator."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import NamedTuple, cast

from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Dependency,
    FeatureSnapshot,
    FeatureSnapshotRejected,
    FundingObservation,
    LifetimeObservation,
    MarketKey,
    Observation,
    ReadWindow,
    ResearchRequest,
    StreamKey,
)
from features.indicators import CandleIndicators, Metric
from features.inputs import (
    FAMILIES,
    FundingState,
    Versions,
    admit,
    authorize_source,
    first_decision,
    funding_attestation,
    funding_payload,
    market_order,
    proof_order,
    record_order,
)
from features.manifest import (
    BoundManifest,
    canonical_bytes,
    evidence_commitment,
    fingerprint,
    finite_field,
)
from features.registry import (
    CANDLE_ONLY,
    DEFAULT_PARAMETERS,
    FEATURE_SET_VERSION,
    TIMEFRAMES,
    FeatureProfile,
    Parameters,
)


class _Window:
    """Contiguous candle cutoffs imply strictly increasing availability."""

    __slots__ = ("count", "last", "source", "step", "width")

    def __init__(self, width: int, source: str, step: int) -> None:
        self.width, self.source, self.step = width, source, step
        self.count = 0
        self.last: Dependency | None = None

    def append(self, evidence: Dependency) -> None:
        if self.count < self.width:
            self.count += 1
        self.last = evidence

    def dependency(self) -> Dependency | None:
        last = self.last
        if last is None or self.count == 1:
            return last
        return Dependency("candle", self.source, last.last_event_ms - (self.count - 1) * self.step,
                          last.last_event_ms, self.count, last.max_available_ms, last.commitment)

    def clear(self) -> None:
        self.count = 0
        self.last = None


class _CandleValues(NamedTuple):
    opening: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None
    buy: float | None
    bad_buy: bool


def _candle_values(record: CandleObservation) -> _CandleValues:
    bar = record.bar
    buy = finite_field(bar.taker_buy_volume)
    return _CandleValues(finite_field(bar.open), finite_field(bar.high), finite_field(bar.low), finite_field(bar.close),
                         finite_field(bar.volume), buy, bar.taker_buy_volume is not None and buy is None)


def _payload(record: CandleObservation, values: _CandleValues) -> tuple[object, ...]:
    return (values, record.quality, record.provenance, record.recovered, record.supersedes)


def _candle_proof_order(record: CandleObservation) -> tuple[tuple[int, str, int, int, str], bytes]:
    return proof_order(record), canonical_bytes(_payload(record, _candle_values(record)))


def _lifetime_payload(record: LifetimeObservation) -> tuple[str, int | None, int | None]:
    return record.generation, record.listed_from_ms, record.tradable_until_ms


@dataclass(slots=True)
class _Stream:
    watermark: int = -1
    last_arrival: int = -1
    failed: str | None = None


@dataclass(slots=True)
class _CandleSlot:
    single: CandleObservation | None = None
    values: _CandleValues | None = None
    revisions: Versions[CandleObservation] | None = None
    invalid_clock: CandleObservation | None = None

    def offer(self, record: CandleObservation, values: _CandleValues) -> None:
        if self.revisions is not None:
            self.revisions.add(record, _payload(record, values))
        elif self.single is None:
            self.single, self.values = record, values
        else:
            assert self.values is not None
            self.revisions = Versions()
            self.revisions.add(self.single, _payload(self.single, self.values))
            self.revisions.add(record, _payload(record, values))
            self.single = self.values = None

    def select(self) -> tuple[CandleObservation | None, str | None]:
        if self.revisions is not None:
            return self.revisions.select()
        if self.single is not None and self.single.supersedes is not None:
            return None, "conflicting_observation"
        return self.single, None

    def candidates(self) -> tuple[CandleObservation, ...]:
        if self.revisions is not None:
            return tuple(self.revisions.candidates.values())
        return (self.single,) if self.single is not None else ()


CandleObserver = Callable[[CandleObservation, str | None], None]


class _Market:
    def __init__(self, key: MarketKey, parameters: Parameters, first: int, source: str,
                 candle_stream: _Stream, funding_stream: _Stream, lifetime_stream: _Stream, *,
                 candle_observer: CandleObserver | None = None) -> None:
        self.key, self.parameters, self.next_decision, self.source = key, parameters, first, source
        self.candle_observer = candle_observer
        self.width = TIMEFRAMES[key.timeframe]
        self.candle_stream = candle_stream
        self.funding_stream = funding_stream
        self.lifetime_stream = lifetime_stream
        self.streams = (candle_stream, funding_stream, lifetime_stream)
        self.slots: dict[int, _CandleSlot] = {}
        self.funding_updates: list[FundingObservation] = []
        self.funding_versions: dict[tuple[int, int], tuple[int, str, Versions[FundingObservation]]] = {}
        self.generation_floor = 0
        self.lifetime_updates: list[LifetimeObservation] = []
        self.funding = FundingState()
        self.lifetime: LifetimeObservation | None = None
        self.lifetime_dep: Dependency | None = None
        self.current: FeatureSnapshot | None = None
        self.rejected: str | None = None
        self.prior_range = _Window(parameters.donchian, source, self.width)
        self.prior_volume = _Window(parameters.volume + 1, source, self.width)
        self.indicators = CandleIndicators(parameters)
        self.segment: Dependency | None = None
        self.chain = ""

    def reset_candles(self) -> None:
        if self.segment is not None:
            self.prior_range.clear()
            self.prior_volume.clear()
            self.indicators = CandleIndicators(self.parameters)
            self.segment = None
        self.chain = ""

    def accepts_funding_due(self, due: int) -> bool:
        end = self.lifetime.tradable_until_ms if self.lifetime else None
        return self.generation_floor <= due and (end is None or due < end)

    def apply_lifetime(self, record: LifetimeObservation) -> None:
        listed, end = record.listed_from_ms, record.tradable_until_ms
        if listed is None and end is None:
            return
        changes_generation = self.lifetime is not None and self.lifetime.generation != record.generation
        floor = self.generation_floor
        if listed is not None:
            floor = listed
        elif changes_generation:
            floor = record.evidence.event_ms
        segment = self.segment
        if changes_generation or (segment is not None and (
            segment.first_event_ms - self.width < floor or (end is not None and segment.last_event_ms > end)
        )):
            self.reset_candles()
        self.generation_floor = floor
        self.funding.restrict_lifetime(floor, end)
        self.lifetime = record
        e = record.evidence
        assert e.available_ms is not None
        self.lifetime_dep = Dependency("lifetime", e.source, e.event_ms, e.event_ms, 1, e.available_ms,
                                       evidence_commitment("", record, _lifetime_payload(record)))

    def _append_price(self, local: Dependency) -> Dependency:
        prev = self.segment
        self.segment = local if prev is None else Dependency(
            "candle", self.source, prev.first_event_ms, local.last_event_ms, prev.sample_count + 1,
            max(prev.max_available_ms, local.max_available_ms), local.commitment,
        )
        return self.segment

    def _return_dependency(self, segment: Dependency, count: int) -> Dependency:
        if segment.sample_count <= count:
            return segment
        event = segment.last_event_ms
        return Dependency("candle", self.source, event - (count - 1) * self.width,
                          event, count, segment.max_available_ms, segment.commitment)

    def candle_metrics(self, slot: _CandleSlot | None) -> tuple[
        tuple[Metric, ...], tuple[Dependency | None, ...], tuple[str, ...],
    ]:
        record, reason = slot.select() if slot else (None, None)
        if slot is not None and slot.invalid_clock is not None:
            reason = reason or "invalid_candle_clock"
        local = None
        flags: tuple[str, ...] = ()
        if record is not None:
            assert slot is not None
            values = slot.values if slot.values is not None else _candle_values(record)
            evidence = record.evidence
            assert evidence.available_ms is not None
            maximum = evidence.available_ms
            if slot.revisions is not None and len(slot.revisions.candidates) > 1:
                for item in sorted(slot.revisions.selected_evidence(), key=lambda row: row.evidence.record_id):
                    assert item.evidence.available_ms is not None
                    maximum = max(maximum, item.evidence.available_ms)
                    self.chain = evidence_commitment(self.chain, item, _payload(item, _candle_values(item)))
            self.chain = evidence_commitment(self.chain, record, _payload(record, values))
            local = Dependency("candle", self.source, evidence.event_ms, evidence.event_ms, 1, maximum, self.chain)
            if record.recovered:
                flags = ("recovered_candle",)
            if record.quality != "COMPLETE":
                reason = "incomplete_candle" if record.quality == "INCOMPLETE" else "unknown_candle_quality"
            opening, high, low, close, volume, buy, bad_buy = values
            if (opening is None or high is None or low is None or close is None
                    or not 0 < low <= opening <= high or not low <= close <= high):
                reason = reason or "invalid_ohlc"
            elif reason is None:
                prior_range = self.prior_range.dependency()
                self.prior_range.append(local)
                if volume is None or volume < 0:
                    self.prior_volume.clear()
                else:
                    self.prior_volume.append(local)
                metrics = self.indicators.update(high, low, close, volume, buy, bad_buy=bad_buy)
                if metrics[6].reason == "damaged_feature_state":
                    self.prior_volume.clear()
                    self.prior_volume.append(local)
                segment = self._append_price(local)
                if self.candle_observer is not None:
                    generation = self.lifetime.generation if self.lifetime is not None else None
                    self.candle_observer(record, generation)
                return metrics, (
                    self._return_dependency(segment, 2), self._return_dependency(segment, 7),
                    segment, segment, segment, segment,
                    self.prior_volume.dependency() or local, local, prior_range or local, prior_range or local,
                ), flags
        if reason is not None and slot is not None:
            sources = list(slot.candidates())
            if slot.invalid_clock is not None:
                sources.append(slot.invalid_clock)
            failure_time = slot.revisions.failure_available_ms if slot.revisions is not None else None
            maximum = failure_time or 0
            commitment = fingerprint(reason.encode())
            for item in sorted(sources, key=_candle_proof_order):
                e = item.evidence
                assert e.available_ms is not None
                maximum = max(maximum, e.available_ms)
                commitment = evidence_commitment(commitment, item, _payload(item, _candle_values(item)))
            if sources or failure_time is not None:
                event = min((source.evidence.event_ms for source in sources), default=maximum)
                local = Dependency("candle", self.source, event, event, len(sources), maximum, commitment)
        self.reset_candles()
        reason = reason or "missing_candle"
        return (Metric(None, reason),) * 10, (local,) * 10, flags


class FeatureEngine:
    """Bind one authorized update stream to a versioned feature provider."""

    def __init__(self, scope: DatasetScope, request: ResearchRequest, profile: FeatureProfile = CANDLE_ONLY,
                 parameters: Parameters = DEFAULT_PARAMETERS, *, expected_manifest: str | None = None,
                 candle_observer: CandleObserver | None = None,
                 prospective_guard: Callable[[], None] | None = None) -> None:
        prospective = request.purpose == "qualified_prospective"
        if prospective and prospective_guard is not None:
            prospective_guard()
        self.windows = admit(scope, request, profile, prospective=prospective_guard is not None)
        self.scope, self.request, self.profile = scope, request, profile
        self._manifest = BoundManifest(profile, parameters, prospective=prospective)
        self.manifest_sha256 = self._manifest.sha256
        if expected_manifest is not None and expected_manifest != self.manifest_sha256:
            raise FeatureSnapshotRejected("feature_manifest_mismatch")
        self._markets = {}
        self._streams = {stream: _Stream() for stream in self.windows}
        self._calendar: dict[int, int] = {}
        self._timeframe_keys: dict[int, tuple[MarketKey, ...]] = {}
        self.failed: str | None = None
        self.notices: Counter[str] = Counter()
        grouped: dict[int, list[MarketKey]] = {}
        for key in sorted(request.markets, key=market_order):
            width = TIMEFRAMES[key.timeframe]
            first = first_decision(request.warmup_start_ms, width, profile.decision_lag_ms)
            if first < request.end_ms:
                self._markets[key] = _Market(key, parameters, first, scope.source,
                                             *(self._streams[StreamKey(key, family)] for family in FAMILIES),
                                             candle_observer=candle_observer)
                self._calendar[width] = first
                grouped.setdefault(width, []).append(key)
        self._timeframe_keys = {width: tuple(keys) for width, keys in grouped.items()}

    def _abort(self, reason: str) -> None:
        self.failed = reason
        raise FeatureSnapshotRejected(reason)

    def _open_stream(self, key: StreamKey) -> _Stream:
        if self.failed is not None:
            raise FeatureSnapshotRejected(self.failed)
        if key not in self._streams:
            self._abort("unauthorized_stream")
        return self._streams[key]

    def _fail_stream(self, key: StreamKey, reason: str) -> None:
        self._streams[key].failed = reason
        market = self._markets.get(key.market)
        if market is not None:
            if key.family == "candle":
                market.slots.clear()
            elif key.family == "funding":
                market.funding_updates.clear()
                market.funding_versions.clear()
                market.funding = FundingState()
            else:
                market.lifetime_updates.clear()
        self.notices[reason] += 1

    def watermark(self, key: StreamKey, available_through_ms: int) -> None:
        stream = self._open_stream(key)
        if type(available_through_ms) is not int or available_through_ms < stream.watermark:
            self._fail_stream(key, "watermark_regressed")
        elif stream.failed is None:
            stream.watermark = available_through_ms

    def _verified(self, key: StreamKey, record: Observation) -> int | None:
        stream = self._open_stream(key)
        if stream.failed is not None:
            return None
        e = record.evidence
        request = self.request
        if e.scope_sha256 != request.scope_sha256 or e.network != request.network or e.source != request.source:
            self._abort("source_binding_mismatch")
        if e.market != key.market:
            self._abort("market_binding_mismatch")
        if not e.availability_ref or e.observed_ms is None or e.available_ms is None:
            self.notices["availability_unproven"] += 1
            return None
        if (type(e.event_ms) is not int or type(e.observed_ms) is not int or type(e.available_ms) is not int
                or not 0 <= e.event_ms <= e.observed_ms <= e.available_ms or not e.record_id):
            self._fail_stream(key, "unorderable_observation")
            return None
        if e.available_ms < stream.last_arrival or e.available_ms <= stream.watermark:
            self._fail_stream(key, "availability_order_violation")
            return None
        stream.last_arrival = e.available_ms
        return e.available_ms

    def _check_candle_interval(self, window: ReadWindow, opened: int, close: int) -> None:
        if opened < window.start_ms or close > window.end_ms:
            self._abort("source_outside_read_window")

    def ingest(self, key: StreamKey, record: Observation) -> None:
        available = self._verified(key, record)
        if available is None or key.market not in self._markets:
            return
        market = self._markets[key.market]
        window = self.windows[key]
        if isinstance(record, CandleObservation) and key.family == "candle":
            opened = record.bar.open_time_ms
            if type(opened) is not int or opened % market.width:
                self.notices["invalid_candle_key"] += 1
                return
            close = opened + market.width
            self._check_candle_interval(window, opened, close)
            cutoff = close + self.profile.decision_lag_ms
            if available > cutoff or cutoff < market.next_decision:
                self.notices["late_candle_observation"] += 1
                return
            if cutoff > market.next_decision + market.width:
                self._fail_stream(key, "input_buffer_limit")
                return
            slot = market.slots.get(cutoff)
            if slot is None:
                if record.evidence.event_ms == close:
                    market.slots[cutoff] = _CandleSlot(record, _candle_values(record))
                else:
                    market.slots[cutoff] = _CandleSlot(invalid_clock=record)
            elif record.evidence.event_ms != close:
                existing = slot.invalid_clock
                if existing is None or _candle_proof_order(record) < _candle_proof_order(existing):
                    slot.invalid_clock = record
            else:
                slot.offer(record, _candle_values(record))
            return
        if not window.start_ms <= record.evidence.event_ms < window.end_ms:
            self._abort("source_outside_read_window")
        if isinstance(record, FundingObservation) and key.family == "funding":
            if (type(record.due_ms) is not int or not self.request.funding_start_ms <= record.due_ms < self.scope.end_ms
                    or record.kind not in ("schedule", "regular", "conflict", "special")
                    or (record.kind == "regular" and record.evidence.event_ms != record.due_ms)
                    or (record.kind in ("conflict", "special") and record.evidence.event_ms < record.due_ms)
                    or (record.kind == "schedule" and (
                        type(record.covered_until_ms) is not int
                        or not record.due_ms < record.covered_until_ms <= self.scope.end_ms
                    ))):
                self.notices["invalid_funding_observation"] += 1
                return
            if record.source_kind != "regular_settlement":
                return
            self._ingest_funding(key, market, record, available)
        elif isinstance(record, LifetimeObservation) and key.family == "lifetime":
            listed, end = record.listed_from_ms, record.tradable_until_ms
            if (not record.generation or any(ts is not None and (type(ts) is not int or ts < 0) for ts in (listed, end))
                    or (listed is not None and end is not None and listed >= end)):
                self.notices["invalid_lifetime_observation"] += 1
            elif record not in market.lifetime_updates:
                if len(market.lifetime_updates) >= 2 or available > market.next_decision + market.width:
                    self._fail_stream(key, "input_buffer_limit")
                else:
                    market.lifetime_updates.append(record)
        else:
            self._fail_stream(key, "unexpected_observation_family")

    def _ingest_funding(self, key: StreamKey, market: _Market, record: FundingObservation, available: int) -> None:
        due = record.due_ms
        decision = market.next_decision
        staged = market.funding_versions
        stage_key = (decision, due)
        pending = market.funding_updates
        staged_attestations = [
            item for item in pending if item.due_ms == due and item.kind == record.kind
        ] if pending and record.kind != "regular" else []
        if available <= decision and stage_key not in staged and not staged_attestations:
            if not market.funding.add(record, available):
                self._fail_stream(key, "input_buffer_limit")
            return
        if available > decision:
            stage_key = (decision + market.width, due)
        pending_keys = {item.due_ms for item in pending} | {key_due for _, key_due in staged}
        if available > stage_key[0] or (due not in pending_keys and len(pending_keys) == 2):
            self._fail_stream(key, "input_buffer_limit")
            return
        if record.kind != "regular":
            self._stage_funding_attestation(market, record, available, staged_attestations)
            return
        if stage_key not in staged:
            staged[stage_key] = available, record.evidence.record_id, Versions()
        first, identity, versions = staged[stage_key]
        if (available, record.evidence.record_id) < (first, identity):
            staged[stage_key] = available, record.evidence.record_id, versions
        # An overflowing bucket keeps its bounded prefix so the effective resolver
        # can identify an earlier cap crossing when it combines both histories.
        versions.add(record, funding_payload(record), keep_prefix=True)

    def _stage_funding_attestation(
        self, market: _Market, record: FundingObservation, available: int,
        staged: list[FundingObservation],
    ) -> None:
        # Keep the best fresh proof for a reset and witnesses for IDs that can
        # still win after the earlier cutoff. Never compact across seal cutoffs.
        decision = market.next_decision
        same = [item for item in staged if (record_order(item)[0] <= decision) == (available <= decision)]
        identities = {min((*same, record), key=record_order).evidence.record_id,
                      market.funding.selected_attestation_id(record)}
        if available > decision:
            earlier = [item for item in staged if record_order(item)[0] <= decision]
            if earlier:
                identities.add(min(earlier, key=record_order).evidence.record_id)
        market.funding_updates[:] = [item for item in market.funding_updates if item not in same]
        for identity in sorted(item for item in identities if item is not None):
            witnesses = tuple(item for item in same if item.evidence.record_id == identity)
            if record.evidence.record_id == identity:
                witnesses = funding_attestation(witnesses, record)
            market.funding_updates.extend(witnesses)

    @property
    def next_decision_ms(self) -> int | None:
        return min(self._calendar.values(), default=None)

    def _at(self, decision: int) -> tuple[MarketKey, ...]:
        groups = [self._timeframe_keys[width] for width, next_ms in self._calendar.items() if next_ms == decision]
        return groups[0] if len(groups) == 1 else tuple(sorted((key for group in groups for key in group), key=market_order))

    def decisions(self) -> Iterator[tuple[int, tuple[MarketKey, ...]]]:
        while (decision := self.next_decision_ms) is not None:
            yield decision, self._at(decision)
            if self.next_decision_ms == decision:
                raise FeatureSnapshotRejected("decision_not_sealed")

    def seal(self, decision: int) -> tuple[FeatureSnapshot, ...]:
        if self.failed is not None:
            raise FeatureSnapshotRejected(self.failed)
        if self.next_decision_ms != decision:
            raise FeatureSnapshotRejected("unexpected_decision")
        group = self._at(decision)
        if any(
            stream.failed is None and stream.watermark < decision
            for market in group
            for stream in self._markets[market].streams
        ):
            raise FeatureSnapshotRejected("unsealed_input_frontier")
        result = []
        for key in group:
            market = self._markets[key]
            snapshot = self._seal_market(market, decision)
            if snapshot is not None:
                result.append(snapshot)
            market.next_decision += market.width
        for width, cutoff in tuple(self._calendar.items()):
            if cutoff == decision:
                if decision + width < self.request.end_ms:
                    self._calendar[width] += width
                else:
                    del self._calendar[width]
        return tuple(result)

    def _apply_lifetime(self, market: _Market, decision: int) -> bool:
        if market.lifetime_updates:
            eligible = [item for item in market.lifetime_updates if (item.evidence.available_ms or 0) <= decision]
            market.lifetime_updates[:] = [item for item in market.lifetime_updates if item not in eligible]
            identities = {} if market.lifetime is None else {market.lifetime.evidence.record_id: market.lifetime}
            for record in eligible:
                prior = identities.setdefault(record.evidence.record_id, record)
                if _lifetime_payload(prior) != _lifetime_payload(record):
                    self._fail_stream(StreamKey(market.key, "lifetime"), "conflicting_observation")
                    if market.lifetime is not None:
                        market.reset_candles()
                        market.funding = FundingState()
                        market.lifetime = market.lifetime_dep = None
                        market.generation_floor = 0
                        return True
                    return False
            for record in sorted(eligible, key=proof_order):
                market.apply_lifetime(record)
        return False

    def _apply_optional_inputs(self, market: _Market, decision: int) -> None:
        funding_invalidated = self._apply_lifetime(market, decision)
        if market.funding_updates or market.funding_versions:
            ready: list[tuple[int, str, int, FundingObservation | Versions[FundingObservation]]] = []
            retained = []
            for funding in market.funding_updates:
                assert funding.evidence.available_ms is not None
                if funding.evidence.available_ms > decision:
                    retained.append(funding)
                elif not funding_invalidated and market.accepts_funding_due(funding.due_ms):
                    ready.append((funding.evidence.available_ms, funding.evidence.record_id, funding.due_ms, funding))
            market.funding_updates[:] = retained
            for (cutoff, due), (available, identity, versions) in tuple(market.funding_versions.items()):
                if cutoff <= decision:
                    del market.funding_versions[cutoff, due]
                    if not funding_invalidated and market.accepts_funding_due(due):
                        ready.append((available, identity, due, versions))
            for available, _, due, update in sorted(ready, key=lambda item: item[:3]):
                success = (market.funding.apply_versions(due, available, update) if isinstance(update, Versions)
                           else market.funding.add(update, available))
                if not success:
                    self._fail_stream(StreamKey(market.key, "funding"), "input_buffer_limit")
                    return

    def _seal_market(self, market: _Market, decision: int) -> FeatureSnapshot | None:
        if market.lifetime_updates or market.funding_updates or market.funding_versions:
            self._apply_optional_inputs(market, decision)
        key = market.key
        market.current = None
        market.rejected = None
        slot = market.slots.pop(decision, None)
        lifetime = market.lifetime
        lifetime_failed = market.lifetime_stream.failed is not None
        if lifetime is not None and not lifetime_failed and (
            decision - self.profile.decision_lag_ms - market.width < market.generation_floor
            or (lifetime.tradable_until_ms is not None and decision >= lifetime.tradable_until_ms)
        ):
            market.reset_candles()
            market.rejected = "outside_instrument_lifetime"
            self.notices[market.rejected] += 1
            return None
        metrics: tuple[Metric, ...]
        dependencies: tuple[Dependency | None, ...]
        flags: tuple[str, ...]
        if market.candle_stream.failed is not None:
            market.reset_candles()
            metrics, dependencies, flags = (Metric(None, "input_stream_failed"),) * 10, (None,) * 10, ()
        else:
            metrics, dependencies, flags = market.candle_metrics(slot)
        if decision < self.request.start_ms:
            return None
        if market.funding_stream.failed is not None:
            funding, funding_dep = Metric(None, "input_stream_failed"), None
        else:
            if lifetime is not None and not lifetime_failed:
                market.funding.restrict_lifetime(market.generation_floor, lifetime.tradable_until_ms)
            funding, funding_dep = market.funding.metric(decision)
        lifetime_dep = None if lifetime_failed else market.lifetime_dep
        if lifetime_dep is None:
            flags = ("lifetime_unverified", *flags)
        metrics = (*metrics, funding)
        dependencies = (*dependencies, funding_dep)
        columns = zip(*metrics, strict=True)
        values = cast(tuple[float | None, ...], next(columns))
        reasons = cast(tuple[str | None, ...], next(columns))
        candle_dep = dependencies[7]
        maximum = candle_dep.max_available_ms if candle_dep is not None else -1
        if funding_dep is not None:
            maximum = max(maximum, funding_dep.max_available_ms)
        if lifetime_dep is not None:
            maximum = max(maximum, lifetime_dep.max_available_ms)
        missing = self._manifest.missing(reasons, lifetime_dep)
        market.current = FeatureSnapshot(
            key.symbol, key.timeframe, self.request.network, decision, FEATURE_SET_VERSION, self.manifest_sha256,
            self.request.scope_sha256, self.scope.evidence_class, values, reasons,
            dependencies, lifetime_dep, maximum if maximum >= 0 else None, flags, missing, self._manifest,
        )
        return market.current

    def snapshot(self, symbol: str, timeframe: str, decision_ms: int) -> FeatureSnapshot:
        if self.failed is not None:
            raise FeatureSnapshotRejected(self.failed)
        market = self._markets.get(MarketKey(symbol, timeframe))
        if market is not None and market.current is not None and market.current.decision_ms == decision_ms:
            return market.current
        if market is not None and decision_ms == market.next_decision - market.width and market.rejected:
            raise FeatureSnapshotRejected(market.rejected)
        raise FeatureSnapshotRejected("snapshot_not_retained")


class _Cursor:
    __slots__ = ("candle_width", "head", "key", "records", "state", "window")

    def __init__(self, window: ReadWindow, state: _Stream, records: Iterator[Observation]) -> None:
        self.window = window
        self.key = window.stream
        self.candle_width = TIMEFRAMES[self.key.market.timeframe] if self.key.family == "candle" else None
        self.state = state
        self.records = records
        self.head = next(records, None)

    def deliver(self, engine: FeatureEngine, decision: int) -> None:
        while self.head is not None:
            available = self.head.evidence.available_ms
            if type(available) is int and available > decision:
                if self.candle_width is not None and isinstance(self.head, CandleObservation):
                    opened = self.head.bar.open_time_ms
                    if type(opened) is int and opened % self.candle_width == 0:
                        engine._check_candle_interval(self.window, opened, opened + self.candle_width)
                self.state.watermark = available - 1
                return
            engine.ingest(self.key, self.head)
            if self.state.failed is not None:
                self.head = None
                return
            self.head = next(self.records, None)
        self.state.watermark = engine.request.end_ms


def replay(scope: DatasetScope, request: ResearchRequest, inputs: ApprovedInputs,
           profile: FeatureProfile = CANDLE_ONLY, parameters: Parameters = DEFAULT_PARAMETERS, *,
           expected_manifest: str | None = None, candle_observer: CandleObserver | None = None,
           prospective_guard: Callable[[], None] | None = None,
           ) -> Iterator[FeatureSnapshot]:
    """Adapt ordered historical sources to the incremental provider."""
    engine = FeatureEngine(scope, request, profile, parameters, expected_manifest=expected_manifest,
                           candle_observer=candle_observer, prospective_guard=prospective_guard)
    authorize_source(inputs, request)
    cursors: dict[StreamKey, _Cursor] = {}
    try:
        for key, window in engine.windows.items():
            if request.purpose == "qualified_prospective" and prospective_guard is not None:
                prospective_guard()
            records = inputs.open(window) if window.start_ms < window.end_ms else iter(())
            cursors[key] = _Cursor(window, engine._streams[key], records)
        per_market = {
            market: tuple(cursors[StreamKey(market, family)] for family in FAMILIES)
            for market in request.markets
        }
        for decision, markets in engine.decisions():
            for market in markets:
                for cursor in per_market[market]:
                    if cursor.state.watermark < decision and cursor.state.failed is None:
                        cursor.deliver(engine, decision)
            yield from engine.seal(decision)
    finally:
        for cursor in cursors.values():
            close = getattr(cursor.records, "close", None)
            if close is not None:
                close()
