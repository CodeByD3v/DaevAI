"""Point-in-time input and output contracts for the feature provider."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple, Protocol, TypeAlias

from strategy.base import Bar

if TYPE_CHECKING:
    from features.manifest import BoundManifest

EvidenceClass: TypeAlias = Literal["synthetic", "qualified_development", "exploratory_development", "qualified_prospective"]
Family: TypeAlias = Literal["candle", "funding", "lifetime"]


class FeatureSnapshotRejected(ValueError):
    """No usable snapshot can be returned for the named reason."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class MarketKey(NamedTuple):
    symbol: str
    timeframe: str


class StreamKey(NamedTuple):
    market: MarketKey
    family: Family


@dataclass(frozen=True, slots=True)
class DatasetScope:
    dataset_id: str
    authorization_id: str
    venue: str
    network: str
    source: str
    evidence_class: EvidenceClass
    provenance_policy: str
    markets: tuple[MarketKey, ...]
    start_ms: int
    end_ms: int
    protected_intervals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class ResearchRequest:
    scope_sha256: str
    network: str
    source: str
    purpose: EvidenceClass
    markets: tuple[MarketKey, ...]
    start_ms: int
    end_ms: int
    warmup_start_ms: int
    funding_start_ms: int


@dataclass(frozen=True, slots=True)
class ReadWindow:
    """Half-open event range. A candle reader may only query fully contained intervals."""

    stream: StreamKey
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class ApprovedInputs:
    """A bound reader that applies the authorized window before querying rows."""

    scope_sha256: str
    network: str
    source: str
    purpose: EvidenceClass
    open: Callable[[ReadWindow], Iterator[Observation]]


@dataclass(frozen=True, slots=True)
class Evidence:
    scope_sha256: str
    network: str
    source: str
    market: MarketKey
    record_id: str
    event_ms: int
    observed_ms: int | None
    available_ms: int | None
    availability_ref: str | None


@dataclass(frozen=True, slots=True)
class CandleObservation:
    evidence: Evidence
    bar: Bar
    quality: str
    provenance: str
    recovered: bool = False
    supersedes: str | None = None


@dataclass(frozen=True, slots=True)
class FundingObservation:
    evidence: Evidence
    due_ms: int
    kind: Literal["schedule", "regular", "conflict", "special"]
    rate: float | None = None
    source_kind: str = "regular_settlement"
    supersedes: str | None = None
    covered_until_ms: int | None = None


@dataclass(frozen=True, slots=True)
class LifetimeObservation:
    evidence: Evidence
    generation: str
    listed_from_ms: int | None = None
    tradable_until_ms: int | None = None


Observation: TypeAlias = CandleObservation | FundingObservation | LifetimeObservation


class Dependency(NamedTuple):
    family: str
    source: str
    first_event_ms: int
    last_event_ms: int
    sample_count: int
    max_available_ms: int
    commitment: str


@dataclass(frozen=True, slots=True)
class FeatureSnapshot:
    symbol: str
    timeframe: str
    network: str
    decision_ms: int
    feature_set_version: str
    manifest_sha256: str
    dataset_scope_sha256: str
    evidence_class: EvidenceClass
    values: tuple[float | None, ...]
    reasons: tuple[str | None, ...]
    input_provenance: tuple[Dependency | None, ...]
    eligibility_provenance: Dependency | None
    max_available_ms: int | None
    quality_flags: tuple[str, ...]
    required_missing: tuple[str, ...]
    bound_manifest: BoundManifest

    @property
    def status(self) -> tuple[str, ...]:
        return tuple("valid" if reason is None else "unavailable" for reason in self.reasons)

    @property
    def abstain(self) -> bool:
        return bool(self.required_missing)

    @property
    def snapshot_sha256(self) -> str:
        from features.manifest import fingerprint, snapshot_bytes

        return fingerprint(snapshot_bytes(self))


class FeatureProvider(Protocol):
    def snapshot(self, symbol: str, timeframe: str, decision_ms: int) -> FeatureSnapshot: ...
