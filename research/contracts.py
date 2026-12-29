"""Immutable v1 records exchanged by the trusted research coordinator."""

from __future__ import annotations

from ipaddress import ip_address
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from research.manifest import canonical_json, digest

BAR_MS = 4 * 60 * 60 * 1000
DAY_MS = 24 * 60 * 60 * 1000
MAX_MARKETS = 519
MAX_PERIODS = 2190
MAX_WARMUP = 256
MAX_FUNDING_PADDING_MS = 7 * DAY_MS
REGISTRATION_BYTES = 1 << 20
MAX_MANIFEST_BYTES = 8 << 20
MAX_SNAPSHOT_BYTES = 1 << 30
MAX_RECORDS = 4_000_000
MAX_SHARD_BYTES = 16 << 20
MAX_SHARD_RECORDS = 65_536
MAX_RECORD_BYTES = 16 << 10
MAX_ARM_CANDLES = 250_000

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Stamp = Annotated[int, Field(ge=0, le=(1 << 63) - 1)]
Count = Annotated[int, Field(ge=0, le=(1 << 31) - 1)]
Family = Literal["trade", "mark", "funding", "lifetime", "quality", "metadata", "labels"]
Purpose = Literal["synthetic", "qualified_development", "exploratory_development", "qualified_prospective"]
Operation = Literal["plan", "snapshot", "run-development", "evaluate-frozen", "verify"]
Outcome = Literal["REJECTED", "ERROR", "INSUFFICIENT", "RECORDED", "PASS", "FAIL"]
Reason = Identifier
TrialState = Literal["STARTED", "EXPOSED", "INTERRUPTED", "ABANDONED", "REJECTED",
                     "ERROR", "INSUFFICIENT", "RECORDED", "PASS", "FAIL"]


class ResearchError(ValueError):
    """Bounded failure reason suitable for redacted evidence."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class SourceContractViolation(ResearchError):
    """An enrolled provider returned a record whose scope cannot be established."""


class SourceRecordRejection(ResearchError):
    """A provider received an authorized row that cannot be normalized."""


class Contract(BaseModel):
    """Only typed fields form the canonical commitment."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True,
                              revalidate_instances="always", allow_inf_nan=False)
    byte_limit: ClassVar[int] = REGISTRATION_BYTES

    @property
    def canonical_bytes(self) -> bytes:
        raw = canonical_json(self.model_dump(mode="json"))
        if len(raw) > self.byte_limit:
            raise ResearchError("contract_size_limit")
        return raw

    @property
    def sha256(self) -> str:
        return digest(self.canonical_bytes)


class Span(Contract):
    """Half-open UTC millisecond interval."""

    start: Stamp
    end: Stamp

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.start >= self.end:
            raise ValueError("empty or reversed interval")
        return self

    def contains(self, other: Span) -> bool:
        return self.start <= other.start and other.end <= self.end

    def overlaps(self, other: Span) -> bool:
        return self.start < other.end and other.start < self.end


PostgresIdentifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]


class PostgresRelation(Contract):
    schema_name: PostgresIdentifier
    relation_name: PostgresIdentifier
    principal: PostgresIdentifier
    descriptor_sha256: Hash


class DatabaseIdentity(Contract):
    database: Identifier
    host: str
    port: Annotated[int, Field(ge=1, le=65535)]

    @field_validator("host")
    @classmethod
    def require_tcp_address(cls, host: str) -> str:
        address = ip_address(host)
        if address.is_unspecified or address.is_multicast or "%" in host:
            raise ValueError("expected an exact TCP server address")
        return str(address)


class EnrolledDatabaseIdentity(DatabaseIdentity):
    """New read authority. Historical endpoint-only pins remain decodable."""

    relation: PostgresRelation


class SourceIdentity(Contract):
    name: Identifier
    venue: Identifier
    network: Identifier
    database: EnrolledDatabaseIdentity | DatabaseIdentity | None = None
    retained_root: Identifier | None = None

    @model_validator(mode="after")
    def check_source(self) -> Self:
        if self.database is None and self.retained_root is None:
            raise ValueError("missing database or retained source binding")
        return self


class ReadWindow(Contract):
    family: Family
    event: Span
    evidence: Span

    def contains(self, other: ReadWindow) -> bool:
        return (self.family == other.family and self.event.contains(other.event)
                and self.evidence.contains(other.evidence))


class SnapshotRef(Contract):
    acquisition_id: Identifier
    content_id: Hash
    manifest_sha256: Hash


class Shard(Contract):
    name: Annotated[str, Field(pattern=r"^shard-[0-9]{6}\.jsonl$")]
    segment: Count
    bucket: Count
    part: Count
    window: ReadWindow
    rows: Annotated[int, Field(gt=0, le=MAX_SHARD_RECORDS)]
    size: Annotated[int, Field(gt=0, le=MAX_SHARD_BYTES)]
    low_event_ms: Stamp
    high_event_ms: Stamp
    sha256_hex: Hash

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if not self.window.event.start <= self.low_event_ms <= self.high_event_ms < self.window.event.end:
            raise ValueError("inconsistent shard bounds")
        return self


class FamilyDictionary(Contract):
    family: Family
    version: Literal[1] = 1
    kinds: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=16)]


class SnapshotManifest(Contract):
    byte_limit: ClassVar[int] = MAX_MANIFEST_BYTES
    schema_version: Literal["daevai.research.snapshot.v1"] = "daevai.research.snapshot.v1"
    codec: Literal["canonical-json-lines.v1"] = "canonical-json-lines.v1"
    acquisition_id: Identifier
    content_id: Hash
    source: SourceIdentity
    source_revision: Identifier
    schema_revision: Identifier
    runtime: str
    purpose: Purpose
    evaluation: Span
    closed_through_ms: Stamp
    markets: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_MARKETS)]
    windows: Annotated[tuple[ReadWindow, ...], Field(min_length=1, max_length=256)]
    families: tuple[FamilyDictionary, ...]
    shards: tuple[Shard, ...]
    started_ms: Stamp
    finished_ms: Stamp
    grant_sha256: Hash
    plan_sha256: Hash
    audit_id: Identifier
    coverage_sha256: Hash
    coverage_bytes: Stamp
    parent: SnapshotRef | None = None

    @property
    def reference(self) -> SnapshotRef:
        return SnapshotRef(acquisition_id=self.acquisition_id, content_id=self.content_id, manifest_sha256=self.sha256)

    def computed_content_id(self) -> str:
        body = self.model_dump(mode="json", include={
            "codec", "purpose", "source_revision", "schema_revision", "evaluation", "closed_through_ms",
            "markets", "windows", "families",
        })
        # Storage routing and transport identity are not normalized source identity.
        body["schema_version"] = "daevai.research.content.v1"
        body["source"] = self.source.model_dump(mode="json", include={"name", "venue", "network"})
        body["shards"] = [shard.model_dump(mode="json", exclude={"name"}) for shard in self.shards]
        return digest(canonical_json(body))


class ScopeGrant(Contract):
    schema_version: Literal["daevai.research.scope.v1"] = "daevai.research.scope.v1"
    grant_id: Identifier
    requester: Identifier
    purpose: Purpose
    source: SourceIdentity
    operations: Annotated[tuple[Operation, ...], Field(min_length=1, max_length=5)]
    markets: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_MARKETS)]
    timeframe: Literal["4h"] = "4h"
    evaluation: Span
    windows: Annotated[tuple[ReadWindow, ...], Field(min_length=1, max_length=256)]
    development_end_ms: Stamp
    closed_through_ms: Stamp
    valid_from_ms: Stamp = 0
    valid_until_ms: Stamp
    snapshots: Annotated[tuple[SnapshotRef, ...], Field(max_length=256)] = ()

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if (self.valid_from_ms >= self.valid_until_ms or len(set(self.markets)) != len(self.markets)
                or len(set(self.operations)) != len(self.operations)
                or len({ref.acquisition_id for ref in self.snapshots}) != len(self.snapshots)):
            raise ValueError("invalid grant cardinality or clock")
        if self.purpose == "qualified_prospective":
            if self.operations != ("evaluate-frozen",) or self.development_end_ms > self.evaluation.start:
                raise ValueError("invalid frozen grant")
        elif ("evaluate-frozen" in self.operations or self.development_end_ms < self.evaluation.end):
            raise ValueError("invalid development grant")
        return self


class ReadPlan(Contract):
    schema_version: Literal["daevai.research.read-plan.v1"] = "daevai.research.read-plan.v1"
    grant_id: Identifier
    grant_sha256: Hash
    requester: Identifier
    source: SourceIdentity
    purpose: Purpose
    markets: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_MARKETS)]
    timeframe: Literal["4h"] = "4h"
    evaluation: Span
    windows: Annotated[tuple[ReadWindow, ...], Field(min_length=1, max_length=256)]
    snapshot: SnapshotRef | None = None

    @model_validator(mode="after")
    def check_workload(self) -> Self:
        if len(set(self.markets)) != len(self.markets):
            raise ValueError("duplicate markets")
        if (self.evaluation.start % BAR_MS or self.evaluation.end % BAR_MS
                or self.evaluation.end - self.evaluation.start > MAX_PERIODS * BAR_MS):
            raise ValueError("unaligned or oversized evaluation")
        for item in self.windows:
            padding = self.evaluation.start - item.event.start
            if item.family in ("trade", "mark") and padding > MAX_WARMUP * BAR_MS:
                raise ValueError("candle warmup exceeds the hard cap")
            if item.family == "funding" and max(padding, item.event.end - self.evaluation.end) > MAX_FUNDING_PADDING_MS:
                raise ValueError("funding padding exceeds the hard cap")
        return self


class ActivePolicy(Contract):
    """Read from the coordinator's authenticated policy provider, never a payload."""

    schema_version: Literal["daevai.research.policy.v1"] = "daevai.research.policy.v1"
    requester: Identifier
    grants: Annotated[tuple[ScopeGrant, ...], Field(max_length=256)]
    protected: Annotated[tuple[Span, ...], Field(max_length=256)]
    revoked: Annotated[tuple[Identifier, ...], Field(max_length=256)] = ()

    @model_validator(mode="after")
    def check_policy(self) -> Self:
        if (len({grant.grant_id for grant in self.grants}) != len(self.grants)
                or any(grant.requester != self.requester for grant in self.grants)
                or any(left.end > right.start for left, right in zip(self.protected, self.protected[1:]))):
            raise ValueError("duplicate grants, mixed requesters or overlapping protection")
        return self


class Budget(Contract):
    configurations: Count
    fits: Count
    evaluations: Count


class Fold(Contract):
    fold_id: Identifier
    train: Span
    validation: Span
    calibration: Span | None = None


class FoldDesign(Contract):
    mode: Literal["expanding", "rolling"]
    folds: Annotated[tuple[Fold, ...], Field(min_length=3, max_length=12)]
    reuse_validation: bool
    embargo_ms: Stamp
    warmup_periods: Annotated[int, Field(ge=0, le=MAX_WARMUP)] = 0
    candle_padding_periods: Count = 0
    funding_padding_ms: Annotated[int, Field(ge=0, le=MAX_FUNDING_PADDING_MS)] = 0
    decision_lag_ms: Annotated[int, Field(ge=0, lt=BAR_MS)] = 0
    liquidation_source: Literal["trade", "mark"] = "mark"
    timeout_negative: bool = False


class Registration(Contract):
    schema_version: Literal["daevai.research.registration.v1"] = "daevai.research.registration.v1"
    registration_id: Identifier
    owner_approval: Identifier
    independent_reviewer: Identifier
    hypothesis: Annotated[str, Field(min_length=1, max_length=4096)]
    registered_ms: Stamp
    purpose: Purpose
    grant_sha256: Hash
    dataset_sha256: Hash
    replay_sha256: Hash
    policy_sha256: Hash
    specification_sha256: Hash
    endpoint: Identifier
    deadline_ms: Stamp
    candidate_budget: Budget
    control_budget: Budget
    retry_limit: Count
    parent_sha256: Hash | None = None
    amendment_reason: Reason | None = None
    folds: FoldDesign | None = None

    @model_validator(mode="after")
    def check_registration(self) -> Self:
        if (self.deadline_ms <= self.registered_ms
                or (self.parent_sha256 is None) != (self.amendment_reason is None)):
            raise ValueError("invalid registration lifecycle")
        return self


class TrialPlan(Contract):
    schema_version: Literal["daevai.research.trial.v1"] = "daevai.research.trial.v1"
    trial_id: Identifier
    registration_id: Identifier
    configuration_sha256: Hash
    kind: Literal["candidate", "control"]
    units: Budget
    retry_of: Identifier | None = None

    @model_validator(mode="after")
    def check_units(self) -> Self:
        if not (self.units.configurations or self.units.fits or self.units.evaluations):
            raise ValueError("a trial must reserve work")
        return self


class TrialResult(Contract):
    schema_version: Literal["daevai.research.result.v1"] = "daevai.research.result.v1"
    attempt_id: Identifier
    outcome: Outcome
    reason: Reason | None = None
    evidence_sha256: Hash | None = None


class Freeze(Contract):
    schema_version: Literal["daevai.research.freeze.v1"] = "daevai.research.freeze.v1"
    freeze_id: Identifier
    registration_id: Identifier
    registration_sha256: Hash
    grant_sha256: Hash
    evaluation: Span
    frozen_ms: Stamp
    candidate_sha256: Hash
    evaluation_code_sha256: Hash
    release_sha256: Hash
    unseen_evidence_sha256: Hash

    @model_validator(mode="after")
    def check_clock(self) -> Self:
        if self.frozen_ms > self.evaluation.start:
            raise ValueError("freeze follows prospective start")
        return self


class TrialEvent(Contract):
    attempt_id: Identifier
    state: TrialState
    utc_ms: Stamp
    reason: Reason | None = None


class AccessEvent(Contract):
    access_id: Identifier
    state: Literal["STARTED", "RECORDED", "INTERRUPTED", "DENIED", "CONTAMINATED"]
    utc_ms: Stamp
    reason: Reason | None = None
    rows: Count | None = None
    byte_count: Stamp | None = None


class SourceCounts(Contract):
    received_records: Count
    validated_records: Count
    rejected_records: Count
    duplicate_records: Count
    retained_records: Count
    decoded_bytes: Stamp
    retained_bytes: Stamp


class InputAccounting(Contract):
    families: dict[Family, SourceCounts]
    completeness: Literal["complete", "incomplete", "unknown"]
    contamination: Literal["none_observed", "possible", "unknown"]
    received_bytes: Stamp | None = None
    reason: Reason | None = None
