"""Coordinator-only P1-D entry points for enrolled offline research."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from contextlib import asynccontextmanager, closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from importlib.metadata import version
from itertools import tee
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    ValidationError,
    model_serializer,
)
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from backtest.engine import funding_qualification
from backtest.funding import PriceSource
from backtest.metrics import max_drawdown
from backtest.models import BacktestConfig
from features.manifest import snapshot_bytes
from features.registry import FeatureProfile
from research.access import InputTracker, ReadLease, authorize, utc_ms
from research.contracts import (
    BAR_MS,
    REGISTRATION_BYTES,
    ActivePolicy,
    Contract,
    Fold,
    Freeze,
    Hash,
    Identifier,
    Operation,
    ReadPlan,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
    Span,
    Stamp,
    TrialPlan,
)
from research.datasets import (
    DatasetStore,
    Scalar,
    SnapshotSource,
    SourceRow,
    VerifiedSnapshot,
    _flush_directory,
)
from research.deployment import check_deployment
from research.folds import (
    FoldPlan,
    Membership,
    PlanningScope,
    admit_retained_labels,
    plan_folds,
)
from research.funding_sensitivity import (
    FundingPriceRegistration,
    adjudicate_price_sensitivity,
    reprice_fixed_path,
)
from research.manifest import canonical_json, decode, digest
from research.postgres import PostgresSource
from research.qualification import (
    FoldCoverage,
    acquisition_coverage,
    historical_coverage,
    realized_power_support,
    reconciled_coverage,
)
from research.registry import Registry, ReportStage, ReportTarget
from research.replay import (
    DecisionRecord,
    EmaReference,
    SealedDecisionInput,
    cash_equity,
    decisions,
    execution_projection,
    run_fold_arm,
    snapshot_decisions,
    stress_costs,
)
from research.report_storage import (
    confirm_unbound_empty,
    present,
    reclaim_stage,
    reclaim_work,
    retire_output,
    stage_path,
    valid_destination,
    work_path,
)
from research.report_storage import identity as report_identity
from research.reports import (
    GateEvidence,
    QualificationCheck,
    binding_sensitivity_failures,
    publish,
    qualify,
    read_verified_artifact,
    verify,
)
from research.robustness import (
    BootstrapSpec,
    PairedFold,
    aligned_differences,
    infer,
    plan_power,
)
from research.study_fit import (
    CandidateRegistration,
    FittedCandidate,
    bind_fit,
    candidate_code_identity,
    fit_phase,
)
from shared.models import Direction
from strategy.base import TradeIntent

_CONTROLS = ("cash", "ema", "take-all")
_FAMILY = tuple(f"{name}-{cost}" for cost in ("base", "stress") for name in _CONTROLS)
_FIXTURE_RELEASE = digest(canonical_json(("decision.json", "synthetic-frozen-release.v1")))
_REPLAY_RELEASE = digest(canonical_json(("decision.json", "synthetic-frozen-replay.v1")))
_INFERENCE_UNSUPPORTED = frozenset(("insufficient_blocks", "insufficient_resample_resolution"))
_COVERAGE_INSUFFICIENT = frozenset(("execution_coverage", "mark_coverage", "funding_coverage"))
_RETURN_PROJECTION = TypeAdapter(tuple[PairedFold, ...])
_SOURCE_REVISION = TypeAdapter(Identifier)


def runtime_identity() -> str:
    parts = {name: version(name) for name in ("numpy", "pydantic", "sqlalchemy", "asyncpg")}
    root = Path(__file__).resolve().parents[1]
    source = {}
    for folder in ("research", "features", "backtest", "strategy", "risk", "shared"):
        for file in (root / folder).glob("*.py"):
            source[f"{folder}/{file.name}"] = digest(file.read_bytes())
    return digest(canonical_json({"interpreter": sys.version, "requirements": parts, "source": source}))


class DevelopmentPowerBasis(Contract):
    registration_id: Identifier
    run_id: Identifier
    dataset_sha256: Hash
    report_projection_sha256: Hash
    paired_returns_sha256: Hash
    reviewed_ms: Stamp
    independent_review_ref: Identifier
    plausibility_sha256: Hash
    stationarity: Literal["supported", "nonstationary", "unproved"]


class StudyQualification(Contract):
    control_programme_id: Identifier
    control_programme_sha256: Hash
    max_drawdown: Annotated[float, Field(gt=0, le=1)]
    funding_price: FundingPriceRegistration | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        fields: dict[str, object] = handler(self)
        if self.funding_price is None:
            fields.pop("funding_price", None)
        return fields


class StudyDesign(Contract):
    runtime_sha256: Hash
    adjudication_ms: Stamp
    profile_id: Identifier
    timing_evidence_ref: Identifier | None
    required_features: tuple[str, ...]
    feature_manifest_sha256: Hash | None = None
    inference: BootstrapSpec
    minimum_effect: Annotated[float, Field(gt=0)]
    target_power: Annotated[float, Field(gt=.5, lt=1)]
    power_window: Span | None = None
    power_basis: DevelopmentPowerBasis | None = None
    qualification: StudyQualification | None = None
    retention_assumption: Annotated[float, Field(gt=0, le=1)] = 1.0
    max_report_bytes: Annotated[int, Field(gt=0)]
    trade_diagnostics: bool = False
    candidate: CandidateRegistration | None = None
    initial_equity: Annotated[float, Field(gt=0)] = 10_000.0
    risk_per_trade: Annotated[float, Field(gt=0, le=.5)] = .01
    leverage: Annotated[float, Field(ge=1)] = 3.0
    max_positions: Annotated[int, Field(gt=0)] = 10

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        fields: dict[str, object] = handler(self)
        if self.power_basis is None:
            fields.pop("power_basis", None)
        if self.qualification is None:
            fields.pop("qualification", None)
        if not self.trade_diagnostics:
            fields.pop("trade_diagnostics", None)
        if self.candidate is None:
            fields.pop("candidate", None)
        return fields


@dataclass(frozen=True, slots=True)
class RunRef:
    run_id: str
    projection_sha256: str


class _SyntheticSource:
    """Deterministic non-market fixtures for the admitted synthetic source path."""

    def __init__(self, grant: ScopeGrant) -> None:
        self.identity = grant.source
        self._markets = tuple(sorted(grant.markets))
        self._window = grant.evaluation

    @asynccontextmanager
    async def open(self, lease: ReadLease) -> AsyncIterator[_SyntheticSource]:
        lease.require_payload()
        yield self

    async def rows(self, window: ReadWindow) -> AsyncIterator[SourceRow]:
        events: Iterator[int]
        if window.family == "lifetime":
            events = iter((window.event.start,))
        elif window.family in ("trade", "mark"):
            events = iter(range(window.event.start, window.event.end, BAR_MS))
        elif window.family == "funding":
            interval = 2 * BAR_MS
            first = ((window.event.start + interval - 1) // interval) * interval
            events = iter(range(first, window.event.end, interval))
        else:
            return
        for event in events:
            stamp = event + BAR_MS if window.family in ("trade", "mark") else event
            if not window.evidence.start <= stamp < window.evidence.end:
                continue
            for number, market in enumerate(self._markets):
                price = 100 + ((event // BAR_MS + 3 * number) % 17) / 5
                ohlc = (price, price + 1.5, price - 1, price)
                data: tuple[Scalar, ...]
                if window.family == "trade":
                    kind = "candle"
                    data = (*ohlc, 10, 1000, 5, 500, 1, "COMPLETE", 1, 1, "synthetic", False, None, None)
                elif window.family == "mark":
                    kind, data = "candle", (*ohlc, "native", None, None)
                elif window.family == "funding":
                    kind, data = "regular", (0.0, 100.0, "reported", "regular_settlement", None, stamp, None, None)
                else:
                    kind, data = "listing", (window.event.start, self._window.end, "g1", "synthetic", None, None)
                yield SourceRow(window.family, market, event, kind, f"{kind}-{event}", stamp, stamp, stamp,
                                "synthetic-clock", data)


class _FixturePolicy:
    def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
        if item.candle is None:
            return None
        price = item.candle.bar.close
        return TradeIntent(Direction.LONG, price - 2, price + 3, 4, rationale="engineering-fixture")

    def reset(self, _symbol: str) -> None:
        pass


class Coordinator:
    """Policy provider and storage root are set by the trusted local operator."""

    def __init__(
        self, registry: Registry, root: Path, root_id: str, active_policy: Callable[[], ActivePolicy], *,
        quota_bytes: int, clock: Callable[[], int] = utc_ms,
        sources: Mapping[SourceIdentity, SnapshotSource] | None = None,
    ) -> None:
        self.registry, self.root = registry, root
        self.active_policy, self.clock = active_policy, clock
        self.store = DatasetStore(registry, root, root_id, quota_bytes=quota_bytes, clock=clock)
        self._sources = {} if sources is None else dict(sources)

    def _source(self, lease: ReadLease) -> SnapshotSource:
        lease.require_payload()
        identity = lease.grant.source
        provider = self._sources.get(identity)
        if provider is not None and provider.identity == identity:
            return provider
        if identity.venue == "synthetic" and identity.database is None:
            return _SyntheticSource(lease.grant)
        raise ResearchError("source_binding_mismatch")

    def _lease(self, grant: ScopeGrant, operation: Operation, ref: SnapshotRef | None = None) -> ReadLease:
        request = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester,
                           source=grant.source, purpose=grant.purpose, markets=grant.markets,
                           evaluation=grant.evaluation, windows=grant.windows, snapshot=ref)
        return authorize(request, self.active_policy, operation, clock=self.clock)

    def _registration(self, registration_id: str) -> tuple[Registration, ScopeGrant]:
        record = self.registry.registration(registration_id)
        active = self.active_policy()
        if active.sha256 != record.policy_sha256:
            raise ResearchError("scope_denied")
        grant = next((item for item in active.grants if item.sha256 == record.grant_sha256), None)
        if grant is None or grant.purpose != record.purpose:
            raise ResearchError("scope_denied")
        return record, grant

    def _design(self, record: Registration) -> StudyDesign:
        design = decode(StudyDesign, self.registry.design(record))
        if (design.runtime_sha256 != runtime_identity() or design.inference.family != _FAMILY
                or design.max_report_bytes > self.store.quota_bytes):
            raise ResearchError("design_mismatch")
        return design

    def _plan(self, record: Registration, lease: ReadLease, design: StudyDesign) -> FoldPlan:
        candidate = design.candidate
        if candidate is not None and (
            record.purpose != "synthetic" or lease.grant.source.venue != "synthetic"
            or lease.operation == "evaluate-frozen" or candidate.source_sha256 != candidate_code_identity()
            or not any(window.family == "labels" for window in lease.windows)
        ):
            raise ResearchError("candidate_fit_unapproved")
        return plan_folds(record, PlanningScope(evaluation=lease.plan.evaluation, windows=lease.windows,
                                                markets=lease.plan.markets, timeframe=lease.plan.timeframe,
                                                development_end_ms=lease.grant.development_end_ms,
                                                frozen=lease.operation == "evaluate-frozen",
                                                protected=self.active_policy().protected,
                                                adjudication_ms=design.adjudication_ms), fit=candidate is not None)

    def _controls(self, design: StudyDesign) -> dict[str, object]:
        registered = design.qualification
        screens = None if registered is None else self.registry.verified_control_screens(
            registered.control_programme_id, registered.control_programme_sha256, design.runtime_sha256,
        )
        if screens is None:
            return {"status": "INSUFFICIENT", "reason": "official_controls_incomplete"}
        return {"status": "AVAILABLE" if all(value.accepted for _, value in screens) else "INSUFFICIENT",
                "screens": {key: asdict(value) for key, value in screens}}

    def _development_power(
        self, record: Registration, design: StudyDesign, lease: ReadLease, *, freeze: Freeze | None = None,
    ) -> dict[str, object]:
        basis, window = design.power_basis, design.power_window
        if basis is None or window is None:
            return {"status": "INSUFFICIENT", "reason": "development_power_evidence_missing"}
        cutoff = min(record.registered_ms, lease.grant.development_end_ms, window.start)
        if freeze is not None:
            cutoff = min(cutoff, freeze.frozen_ms)
            if window != freeze.evaluation or window.end > record.deadline_ms or record.folds is None:
                raise ResearchError("invalid_power_basis")
        if (basis.registration_id == record.registration_id or basis.reviewed_ms > cutoff
                or basis.plausibility_sha256 != design.inference.plausibility_sha256):
            raise ResearchError("invalid_power_basis")
        if basis.stationarity != "supported":
            return {"status": "INSUFFICIENT", "reason": "development_power_stationarity",
                    "basis_sha256": basis.sha256}
        prior = self.registry.registration(basis.registration_id)
        if (prior.purpose != "qualified_development"
                and (prior.purpose != "synthetic" or lease.grant.source.venue != "synthetic")):
            raise ResearchError("invalid_power_basis")
        if (prior.dataset_sha256 != basis.dataset_sha256 or prior.folds is None
                or max(fold.validation.end for fold in prior.folds.folds) > basis.reviewed_ms):
            raise ResearchError("invalid_power_basis")
        grant = next((entry for entry in self.active_policy().grants if entry.sha256 == prior.grant_sha256), None)
        if grant is None or grant.purpose != prior.purpose:
            raise ResearchError("scope_denied")
        prior_synthetic = grant.source.venue == "synthetic"
        if prior_synthetic and lease.grant.source.venue != "synthetic":
            raise ResearchError("invalid_power_basis")
        prior_lease = self._lease(grant, "verify")
        path, projection, manifest_sha = self.registry.released_run(basis.run_id, prior.registration_id, grant.requester)
        if projection != basis.report_projection_sha256 or not valid_destination(path):
            raise ResearchError("report_integrity")
        prior_lease.recheck()
        manifest = verify(self.root / path, max_bytes=self.store.quota_bytes, expected_projection=projection,
                          expected_manifest=manifest_sha)
        semantic, operation = manifest.get("semantic"), manifest.get("operation")
        if not isinstance(semantic, dict) or not isinstance(operation, dict):
            raise ResearchError("report_integrity")
        published = operation.get("utc_ms")
        snapshot = operation.get("snapshot")
        if (semantic.get("status") != "RECORDED" or semantic.get("evidence_class") != prior.purpose
                or semantic.get("registration_sha256") != prior.sha256 or operation.get("run_id") != basis.run_id
                or not isinstance(snapshot, dict) or snapshot.get("manifest_sha256") != basis.dataset_sha256
                or type(published) is not int
                or not max(prior.registered_ms, max(fold.validation.end for fold in prior.folds.folds))
                <= published <= basis.reviewed_ms):
            raise ResearchError("invalid_power_basis")
        prior_lease.recheck()
        if prior.purpose == "qualified_development":
            inventory = manifest.get("artifacts")
            entry = inventory.get("qualification.json") if isinstance(inventory, dict) else None
            if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
                return {"status": "INSUFFICIENT", "reason": "development_power_coverage_unverified",
                        "basis_sha256": basis.sha256}
            payload = read_verified_artifact(
                self.root / path, manifest, "qualification.json",
                expected_sha256=entry["sha256"], max_bytes=REGISTRATION_BYTES,
            )
            try:
                qualification = json.loads(payload)
            except (UnicodeError, ValueError):
                raise ResearchError("report_integrity") from None
            gates = qualification.get("gates") if isinstance(qualification, dict) else None
            audits = qualification.get("historical_coverage") if isinstance(qualification, dict) else None
            if isinstance(gates, dict) and gates.get("synthetic") is not prior_synthetic:
                raise ResearchError("report_integrity")
            if (not isinstance(gates, dict) or gates.get("coverage") is not True or not isinstance(audits, list)
                    or len(audits) != len(prior.folds.folds)
                    or any(not isinstance(audit, dict) or audit.get("fold_id") != fold.fold_id
                           or audit.get("acquisition_id") != snapshot.get("acquisition_id")
                           or audit.get("content_id") != snapshot.get("content_id")
                           or audit.get("exclusions") != {}
                           for audit, fold in zip(audits, prior.folds.folds, strict=True))):
                return {"status": "INSUFFICIENT", "reason": "development_power_coverage_unverified",
                        "basis_sha256": basis.sha256}
            prior_lease.recheck()
        raw = read_verified_artifact(self.root / path, manifest, "paired-returns.json",
                                     expected_sha256=basis.paired_returns_sha256, max_bytes=REGISTRATION_BYTES)
        try:
            folds = _RETURN_PROJECTION.validate_json(raw, strict=True)
        except ValidationError:
            raise ResearchError("invalid_power_basis") from None
        if (len(folds) != len(prior.folds.folds) or any(
            item.fold_id != fold.fold_id or item.start_ms != fold.validation.start
            or item.start_ms + len(item.rows) * BAR_MS != fold.validation.end or item.family != design.inference.family
            for item, fold in zip(folds, prior.folds.folds, strict=True)
        )):
            raise ResearchError("invalid_power_basis")
        try:
            result = plan_power(
                folds, design.inference, effects=dict.fromkeys(design.inference.family, design.minimum_effect),
                target=design.target_power, holdout_start_ms=window.start,
                deadline_ms=window.end, retention=design.retention_assumption,
            )
        except ResearchError as error:
            if error.reason not in ("insufficient_blocks", "invalid_power_basis"):
                raise
            return {"status": "INSUFFICIENT", "reason": error.reason, "basis_sha256": basis.sha256}
        evidence: dict[str, object] = {**asdict(result), "basis_sha256": basis.sha256}
        if freeze is not None:
            assert record.folds is not None
            scheduled = sum((fold.validation.end - fold.validation.start) // BAR_MS for fold in record.folds.folds)
            usable = int(scheduled * design.retention_assumption)
            evidence.update(scheduled_validation_periods=scheduled, planned_usable_periods=usable)
            if usable < result.required_periods:
                return {**evidence, "status": "INSUFFICIENT", "reason": "registered_folds_underpowered"}
        return {**evidence, "status": "AVAILABLE" if result.meets_deadline else "INSUFFICIENT"}

    def plan(self, registration_id: str) -> FoldPlan:
        record, grant = self._registration(registration_id)
        lease = self._lease(grant, "plan")
        return self._plan(record, lease, self._design(record))

    def _snapshot_lease(self, grant_id: str) -> ReadLease:
        grant = next((item for item in self.active_policy().grants if item.grant_id == grant_id), None)
        if grant is None or grant.purpose == "qualified_prospective":
            raise ResearchError("scope_denied")
        return self._lease(grant, "snapshot")

    async def snapshot(self, grant_id: str, out: Path) -> SnapshotRef:
        lease = self._snapshot_lease(grant_id)
        return await self.store.extract(lease, self._source(lease), out)

    def recover_snapshot(self, grant_id: str, acquisition_id: str) -> SnapshotRef:
        return self.store.recover_development(self._snapshot_lease(grant_id), acquisition_id)

    def _output(self, path: Path) -> None:
        if path.parent != self.root or not valid_destination(path.name) or os.path.lexists(path):
            raise ResearchError("invalid_report_output")

    def _report_target(
        self, lease: ReadLease, out: Path, max_bytes: int, *, needs_workspace: bool = True,
    ) -> ReportTarget:
        lease.recheck()
        self._output(out)
        return ReportTarget(lease.grant.requester, lease.grant.sha256, self.store.root_id, report_identity(self.root),
                            out.name, self.store.quota_bytes, max_bytes, needs_workspace)

    def _report_stage(self, lease: ReadLease, registration_id: str, run_id: str) -> ReportStage | None:
        return self.registry.report_stage(run_id, registration_id, lease, self.store.root_id, report_identity(self.root))

    @contextmanager
    def _report_workspace(self, lease: ReadLease, registration_id: str, run_id: str) -> Iterator[tuple[Path, int]]:
        state = self._report_stage(lease, registration_id, run_id)
        if state is None or state.state != "RESERVED" or state.work_identity is not None or state.work_bytes <= 0:
            raise ResearchError("report_integrity")
        path = work_path(self.root, state.token)
        try:
            path.mkdir(mode=0o700)
            _flush_directory(path.parent)
        except OSError:
            raise ResearchError("report_publication") from None
        key = report_identity(path)
        self.registry.bind_report_work(run_id, key)
        try:
            yield path, state.work_bytes
        finally:
            reclaim_work(path, key)

    def _publish(
        self, out: Path, lease: ReadLease, registration_id: str, run_id: str,
        semantic: Mapping[str, object], artifacts: Mapping[str, object], operation: Mapping[str, object],
        *, optional_diagnostics: object | None = None,
    ) -> dict[str, object]:
        state = self._report_stage(lease, registration_id, run_id)
        if state is None or state.state != "RESERVED" or state.destination != out.name:
            raise ResearchError("report_integrity")
        stage = stage_path(self.root, state.token)
        bound: str | None = None

        def bind(key: str) -> None:
            nonlocal bound
            self.registry.bind_report_stage(run_id, key)
            bound = key

        def check() -> None:
            lease.recheck()
            if bound is None or report_identity(stage) != bound:
                raise ResearchError("report_integrity")

        manifest = publish(out, semantic, artifacts, operation=operation, max_bytes=state.reserved_bytes,
                           before_promotion=check, managed_stage=stage, optional_diagnostics=optional_diagnostics,
                           bind_stage=bind, prepare=lambda size, projection, manifest_sha: self.registry.prepare_report(
                               run_id, size, projection, manifest_sha,
                           ))
        lease.recheck()
        if report_identity(out) != bound:
            raise ResearchError("report_integrity")
        return manifest

    def run_development(self, registration_id: str, trial_id: str, acquisition_id: str, out: Path) -> RunRef:
        self._output(out)
        record, grant = self._registration(registration_id)
        if record.purpose == "qualified_prospective":
            raise ResearchError("development_data_unapproved")
        reference = next((item for item in grant.snapshots if item.acquisition_id == acquisition_id), None)
        if reference is None or reference.manifest_sha256 != record.dataset_sha256:
            raise ResearchError("scope_denied")
        lease = self._lease(grant, "run-development", reference)
        spec = self._design(record)
        plan = self._plan(record, lease, spec)
        if plan.design.liquidation_source == "trade" and any(item.family == "mark" for item in lease.windows):
            raise ResearchError("trade_projection_has_mark_input")
        trial = self.registry.trial(registration_id, trial_id)
        fits = 0 if spec.candidate is None else sum(1 + int(fold.calibration is not None) for fold in plan.folds)
        if trial.kind != "candidate" or trial.units.evaluations != 9 * len(plan.folds) or trial.units.fits != fits:
            raise ResearchError("trial_work_mismatch")
        with self.registry.replay_worker():
            return self._run_development(record, trial, lease, reference, plan, spec, out)

    def _run_development(
        self, record: Registration, trial: TrialPlan, lease: ReadLease,
        reference: SnapshotRef, plan: FoldPlan, spec: StudyDesign, out: Path,
    ) -> RunRef:
        registration_id = record.registration_id
        attempt = self.registry.reserve(trial, report=self._report_target(lease, out, spec.max_report_bytes))
        try:
            power = self._development_power(record, spec, lease)
            with (self._report_workspace(lease, registration_id, attempt) as (private, work_bytes),
                  self.store.open_snapshot(lease, reference, private_root=private, work_bytes=work_bytes) as snapshot):
                outputs = _study_outputs(snapshot, plan, spec, private, power=power, controls=self._controls(spec))
            self.registry.expose(attempt)
            decision = outputs["decision.json"]
            assert isinstance(decision, dict)
            status = decision["status"]
            assert status in ("RECORDED", "INSUFFICIENT")
            semantic = {
                "registration_sha256": record.sha256, "study_design_sha256": spec.sha256,
                "snapshot_content_id": reference.content_id, "fold_plan_sha256": plan.sha256,
                "decision_sha256": digest(canonical_json(outputs.get("decisions.json"))),
                "execution_sha256": digest(canonical_json(outputs.get("financial.json"))),
                "evidence_class": record.purpose, "status": status,
            }
            lease.recheck()
            diagnostics = outputs.pop("trade-diagnostics.json", None)
            manifest = self._publish(out, lease, registration_id, attempt, semantic, outputs, {
                "run_id": attempt, "trial_id": trial.trial_id, "utc_ms": self.clock(),
                "snapshot": reference.model_dump(mode="json"), "access_scope_sha256": lease.plan.sha256,
            }, optional_diagnostics=diagnostics)
            projection = str(manifest["projection_sha256"])
            self.registry.record_release(
                attempt, registration_id, lease.grant.requester, out.name, projection, digest(canonical_json(manifest)),
                lease=lease, report_root=self.root, trial_completion=(status, decision["reason"] if status == "INSUFFICIENT" else None),
            )
        except Exception as error:
            self.registry.finish(attempt, "ERROR", error.reason if isinstance(error, ResearchError) else "execution_error")
            raise
        return RunRef(attempt, projection)

    def evaluate_frozen(self, freeze_id: str, out: Path) -> RunRef:
        """Consume an authorized synthetic freeze and publish only its enrolled release."""
        self._output(out)
        freeze = self.registry.freeze(freeze_id)
        record, grant = self._registration(freeze.registration_id)
        if grant.source.venue != "synthetic" or freeze.release_sha256 not in (_FIXTURE_RELEASE, _REPLAY_RELEASE):
            raise ResearchError("frozen_release_unapproved")
        lease = self._lease(grant, "evaluate-frozen")
        with self.registry.replay_worker():
            if freeze.release_sha256 == _REPLAY_RELEASE:
                return asyncio.run(self._evaluate_frozen_replay(record, freeze, lease, out))
            run_id = freeze.freeze_id
            target = self._report_target(lease, out, min(64 << 10, self.store.quota_bytes), needs_workspace=False)
            with self.registry.frozen_access(lease, freeze, report=target) as enrolled:
                enrolled.require_payload()
                enrolled.track_source(InputTracker(complete=True))
            fields = {"status": "INSUFFICIENT", "reason": "synthetic_freeze_fixture",
                      "freeze_sha256": freeze.sha256}
            self.registry.require_frozen_clean(freeze)
            manifest = self._publish(out, lease, record.registration_id, run_id,
                                     {"registration_sha256": record.sha256, **fields},
                                     {"decision.json": fields}, {"run_id": run_id, "utc_ms": self.clock()})
            projection = str(manifest["projection_sha256"])
            self.registry.record_release(run_id, record.registration_id, grant.requester, out.name, projection,
                                         digest(canonical_json(manifest)), lease=lease, report_root=self.root,
                                         frozen_grant_sha=freeze.grant_sha256)
            return RunRef(run_id, projection)

    async def _evaluate_frozen_replay(
        self, record: Registration, freeze: Freeze, lease: ReadLease, out: Path,
    ) -> RunRef:
        spec = self._design(record)
        code = spec.runtime_sha256
        if (freeze.evaluation_code_sha256 != code
                or freeze.candidate_sha256 != digest(canonical_json(("engineering-fixture.v1", code)))
                or freeze.unseen_evidence_sha256 != digest(canonical_json((
                    "synthetic-unseen-fixture.v1", lease.grant.sha256, freeze.frozen_ms,
                )))
                or spec.adjudication_ms > self.clock()
                or any(window.family == "labels" for window in lease.windows)):
            raise ResearchError("freeze_mismatch")
        plan = self._plan(record, lease, spec)
        if (record.candidate_budget.evaluations != 9 * len(plan.folds) or record.candidate_budget.fits
                or (plan.design.liquidation_source == "trade" and any(window.family == "mark" for window in lease.windows))):
            raise ResearchError("trial_work_mismatch")
        power = self._development_power(record, spec, lease, freeze=freeze)
        reason = power.get("reason")
        if power["status"] != "AVAILABLE" and (
            spec.power_basis is not None or reason == "registered_folds_underpowered"
        ):
            denial = reason if isinstance(reason, str) else "registered_power_deadline"
            self.registry._log_denial(freeze.freeze_id, denial)
            raise ResearchError(denial)
        controls = self._controls(spec)
        target = self._report_target(lease, out, min(64 << 10, spec.max_report_bytes))
        with (self.registry.frozen_access(lease, freeze, report=target) as enrolled,
              self._report_workspace(lease, record.registration_id, freeze.freeze_id) as (private, work_bytes)):
            async with self.store.capture_frozen(
                enrolled, self._source(enrolled), record.dataset_sha256, private_root=private, work_bytes=work_bytes,
            ) as snapshot:
                outputs = _study_outputs(snapshot, plan, spec, private, power=power, controls=controls, freeze=freeze)
                reference = snapshot.manifest.reference
        inference, decision = outputs.get("inference.json"), outputs["decision.json"]
        assert isinstance(decision, dict)
        fields = {"status": decision["status"], "reason": decision["reason"],
                  "freeze_sha256": freeze.sha256, "folds": len(plan.folds),
                  "inference_status": "available" if isinstance(inference, dict) and "lengths" in inference
                  else "insufficient"}
        self.registry.require_frozen_clean(freeze)
        manifest = self._publish(
            out, lease, record.registration_id, freeze.freeze_id,
            {"registration_sha256": record.sha256, "dataset_content_id": reference.content_id, **fields},
            {"decision.json": fields}, {
                "run_id": freeze.freeze_id, "utc_ms": self.clock(),
                "snapshot": reference.model_dump(mode="json"), "access_scope_sha256": lease.plan.sha256,
            },
        )
        projection = str(manifest["projection_sha256"])
        self.registry.record_release(freeze.freeze_id, record.registration_id, lease.grant.requester, out.name,
                                     projection, digest(canonical_json(manifest)), lease=lease, report_root=self.root,
                                     frozen_grant_sha=freeze.grant_sha256)
        return RunRef(freeze.freeze_id, projection)

    def recover_report(self, registration_id: str, run_id: str) -> str:
        """Retire the interrupted attempt and reclaim its checked output without replay."""
        record, grant = self._registration(registration_id)
        if record.purpose == "qualified_prospective":
            freeze = self.registry.freeze(run_id)
            if freeze.registration_id != registration_id or freeze.release_sha256 not in (_FIXTURE_RELEASE, _REPLAY_RELEASE):
                raise ResearchError("scope_denied")
            lease = self._lease(grant, "evaluate-frozen")
        else:
            freeze = None
            lease = self._lease(grant, "verify")
        with self.registry.replay_worker():
            state = self._report_stage(lease, registration_id, run_id)
            terminal = (self.registry.recover_frozen_report(freeze) if freeze is not None
                        else self.registry.recover_trial_report(registration_id, run_id))
            if state is not None and state.state not in ("RELEASED", "CLEANED"):
                self._reclaim_report(lease, run_id, state)
            return terminal

    def _reclaim_report(self, lease: ReadLease, run_id: str, state: ReportStage) -> None:
        if not valid_destination(state.destination):
            raise ResearchError("report_integrity")
        pending = stage_path(self.root, state.token)
        out = self.root / state.destination
        lease.recheck()
        root_identity = report_identity(self.root)
        work = work_path(self.root, state.token)
        unbound_work = None
        if state.work_identity is None:
            unbound_work = confirm_unbound_empty(work)
        else:
            reclaim_work(work, state.work_identity)
        if not present(pending) and state.state == "PREPARED" and present(out):
            if (state.identity != report_identity(out) or state.projection is None or state.manifest_sha is None):
                raise ResearchError("report_integrity")
            verify(out, max_bytes=state.reserved_bytes, expected_projection=state.projection,
                   expected_manifest=state.manifest_sha)
            lease.recheck()
            if not retire_output(out, pending, state.identity):
                raise ResearchError("report_integrity")
        unbound_stage = None
        if state.identity is None:
            unbound_stage = confirm_unbound_empty(pending)
        else:
            reclaim_stage(pending, state.identity)
        if report_identity(self.root) != root_identity:
            raise ResearchError("report_integrity")
        lease.recheck()
        self.registry.finish_report_cleanup(run_id, unbound_workspace=unbound_work, unbound_stage=unbound_stage)

    def recover_trial(self, registration_id: str, trial_id: str) -> tuple[str, str]:
        record, grant = self._registration(registration_id)
        if record.purpose == "qualified_prospective":
            raise ResearchError("scope_denied")
        self._lease(grant, "verify").recheck()
        run_id = self.registry.report_attempt_id(registration_id, trial_id)
        return run_id, self.recover_report(registration_id, run_id)

    def account_legacy_report(self, registration_id: str, run_id: str) -> int:
        lease = self._released_report_lease(registration_id, run_id)
        if lease.grant.source.retained_root != self.store.root_id:
            raise ResearchError("scope_denied")
        with self.registry.replay_worker():
            return self.registry.account_legacy_report(run_id, registration_id, lease, self.root, self.store.quota_bytes)

    def _released_report_lease(self, registration_id: str, run_id: str) -> ReadLease:
        record, grant = self._registration(registration_id)
        if record.purpose == "qualified_prospective":
            freeze = self.registry.freeze(run_id)
            if freeze.registration_id != registration_id or freeze.release_sha256 not in (_FIXTURE_RELEASE, _REPLAY_RELEASE):
                raise ResearchError("scope_denied")
            self.registry.require_frozen_clean(freeze)
            return self._lease(grant, "evaluate-frozen")
        return self._lease(grant, "verify")

    def verify(self, registration_id: str, run_id: str) -> dict[str, object]:
        lease = self._released_report_lease(registration_id, run_id)
        lease.recheck()
        path, expected, manifest_sha = self.registry.released_run(run_id, registration_id, lease.grant.requester)
        if not valid_destination(path):
            raise ResearchError("report_integrity")
        return verify(self.root / path, max_bytes=self.store.quota_bytes, expected_projection=expected,
                      expected_manifest=manifest_sha)


def _orders(
    records: Iterable[DecisionRecord], name: str, fitted: FittedCandidate | None = None,
) -> Iterator[tuple[int, str, TradeIntent]]:
    for row in records:
        if row.intent is None:
            continue
        if name == "candidate":
            parity = 0 if fitted is None else fitted.selection_parity
            if (row.cutoff_ms // BAR_MS) % 2 != parity or fitted is not None and not fitted.enabled:
                continue
        yield row.release_ms, row.symbol, row.intent


def _study_membership(
    snapshot: VerifiedSnapshot, plan: FoldPlan, limit: int,
) -> tuple[Membership, ...]:
    rows = []
    remaining = limit
    if any(window.family == "labels" for window in snapshot.manifest.windows):
        with closing(snapshot.rows()) as stream:
            for membership in admit_retained_labels(plan, stream):
                remaining -= len(membership.canonical_bytes) + 1
                if remaining < 0:
                    raise ResearchError("report_size_limit")
                rows.append(membership)
    return tuple(rows)


def _fit_registered(
    candidate: CandidateRegistration, snapshot: VerifiedSnapshot, plan: FoldPlan, fold: Fold,
    membership: tuple[Membership, ...], profile: FeatureProfile, design: StudyDesign, private: Path,
) -> FittedCandidate:
    def phase_fit(span: Span, partition: str):
        warm = span.start - plan.design.warmup_periods * BAR_MS
        funding = span.start - plan.design.funding_padding_ms
        labels = (item.label for item in membership if item.fold_id == fold.fold_id and item.partition == partition
                  and item.reason is None)
        if warm + BAR_MS + profile.decision_lag_ms >= span.end:
            return fit_phase((), labels, span)
        with closing(snapshot_decisions(snapshot, span, warmup_start_ms=warm, funding_start_ms=funding,
                                        profile=profile, private_root=private,
                                        expected_manifest=design.feature_manifest_sha256)) as stream:
            return fit_phase(stream, labels, span)

    training = phase_fit(fold.train, "train")
    calibration = None if fold.calibration is None else phase_fit(fold.calibration, "calibration")
    return bind_fit(candidate, training, calibration)


def _study_outputs(
    snapshot: VerifiedSnapshot, plan: FoldPlan, design: StudyDesign, private: Path, *,
    power: dict[str, object], controls: dict[str, object], freeze: Freeze | None = None,
) -> dict[str, object]:
    try:
        return _run_study(snapshot, plan, design, private, power=power, controls=controls, freeze=freeze)
    except ResearchError as error:
        if error.reason not in _COVERAGE_INSUFFICIENT:
            raise
        return {
            "decision.json": {"status": "INSUFFICIENT", "reason": error.reason},
            "folds.json": plan.model_dump(mode="json"), "coverage.json": acquisition_coverage(snapshot),
            "power.json": power,
        }


def _run_study(
    snapshot: VerifiedSnapshot, plan: FoldPlan, design: StudyDesign, private: Path, *,
    power: dict[str, object], controls: dict[str, object], freeze: Freeze | None = None,
) -> dict[str, object]:
    profile = FeatureProfile(design.profile_id, design.required_features, decision_lag_ms=plan.design.decision_lag_ms,
                             timing_evidence_ref=design.timing_evidence_ref)
    mark = plan.design.liquidation_source == "mark"
    config = BacktestConfig(timeframe="4h", liquidation_source=plan.design.liquidation_source, funding_mode="strict",
                            initial_equity=design.initial_equity, leverage=design.leverage,
                            max_positions=design.max_positions, risk_per_trade=design.risk_per_trade)
    embedded_audit = acquisition_coverage(snapshot)
    membership = _study_membership(snapshot, plan, design.max_report_bytes)
    fit_evidence: list[dict[str, object]] = []
    coverage_evidence: list[FoldCoverage] = []
    replay_denial: str | None = None
    portfolio: list[PairedFold] = []
    financial: list[dict[str, object]] = []
    decisions_log: list[dict[str, object]] = []
    diagnostic_arms: list[dict[str, object]] = []
    capture_diagnostics = design.trade_diagnostics and freeze is None
    drawdowns: list[float] = []
    alternate_drawdowns: list[float] = []
    alternate_portfolio: list[PairedFold] = []
    price_arms: list[dict[str, object]] = []
    price_plan = None if design.qualification is None else design.qualification.funding_price
    price_preapproved = (price_plan is not None and price_plan.source_sha256 == snapshot.manifest.source.sha256)
    for fold in plan.folds:
        span = fold.validation
        warm = span.start - plan.design.warmup_periods * BAR_MS
        funding_start = span.start - plan.design.funding_padding_ms
        funding_window = Span(start=funding_start, end=max(span.end + plan.design.funding_padding_ms, span.end + 1))
        exclusions: dict[str, set[str]] = defaultdict(set)

        def unavailable(symbol: str, reason: str, unavailable_by_market: dict[str, set[str]] = exclusions) -> None:
            unavailable_by_market[symbol].add(reason)

        adjudicated_digest = sha256(b"daevai.execution-input.v1\n")
        adjudicated_counts: Counter[str] = Counter()

        def commit_execution(
            row: SourceRow, update: Callable[[bytes], None] = adjudicated_digest.update,
            counts: Counter[str] = adjudicated_counts,
        ) -> None:
            update(canonical_json(asdict(row)) + b"\n")
            counts[row.family] += 1

        with closing(snapshot.rows()) as rows:
            execution = execution_projection(rows, plan.scope.markets, span, config,
                                             adjudication_ms=design.adjudication_ms, warmup_start_ms=warm,
                                             funding_window=funding_window, unavailable=unavailable,
                                             selected_evidence=commit_execution if freeze is None else None)
        _, funding_exclusions = funding_qualification(execution.funding, execution.trade, BAR_MS, span.start)
        for symbol in funding_exclusions:
            unavailable(symbol, "funding_coverage")
        audited = historical_coverage(
            snapshot, execution, fold_id=fold.fold_id, markets=plan.scope.markets, warm_start=warm,
            funding=funding_window, cutoff=design.adjudication_ms, mark=mark, execution_exclusions=exclusions,
        )
        coverage_evidence.append(audited)
        reasons = {reason for values in audited.exclusions.values() for reason in values}
        blocking = (
            ("execution_conflict", "execution_conflict"),
            ("execution_coverage", "execution_coverage"),
            ("trade_projection_mismatch", "execution_coverage"),
            ("funding_coverage", "funding_coverage"),
            ("mark_projection_mismatch", "mark_coverage"),
        )
        if replay_denial is None:
            replay_denial = next((reason for condition, reason in blocking if condition in reasons), None)
        if (replay_denial is None and freeze is not None and snapshot.manifest.source.venue != "synthetic"
                and not audited.supported):
            replay_denial = "historical_coverage_unqualified"
        if replay_denial is not None:
            continue

        def sealed(window: Span = span, begin: int = warm, funding: int = funding_start) -> Iterator[SealedDecisionInput]:
            return snapshot_decisions(snapshot, window, warmup_start_ms=begin, funding_start_ms=funding,
                                      profile=profile, private_root=private,
                                      expected_manifest=design.feature_manifest_sha256)

        fitted = None
        if design.candidate is not None:
            try:
                fitted = _fit_registered(design.candidate, snapshot, plan, fold, membership, profile, design, private)
            except ResearchError as error:
                if error.reason != "insufficient_candidate_fit":
                    raise
                fit_evidence.append({"fold_id": fold.fold_id, "status": "INSUFFICIENT", "reason": error.reason})
                replay_denial = error.reason
                continue
            fit_evidence.append({"fold_id": fold.fold_id, "status": "AVAILABLE",
                                 "state_sha256": fitted.commitment, **asdict(fitted)})
        causal_digest = sha256(b"daevai.causal-input.v1\n")

        def witnessed(update: Callable[[bytes], None] = causal_digest.update) -> Iterator[SealedDecisionInput]:
            for item in sealed():
                if freeze is None:
                    evidence = None if item.candle is None else asdict(item.candle.evidence)
                    update(canonical_json((item.generation, evidence, digest(snapshot_bytes(item.snapshot)))) + b"\n")
                yield item

        left, right = tee(witnessed())
        cohort, ema = [], []
        for candidate_decision, ema_decision in zip(
            decisions(left, _FixturePolicy(), span), decisions(right, EmaReference(), span), strict=True,
        ):
            cohort.append(candidate_decision)
            ema.append(ema_decision)
        decisions_log.append({
            "fold_id": fold.fold_id, "cohort": [asdict(item) for item in cohort],
            "ema": [asdict(item) for item in ema],
            **({"provenance": {
                "adjudication_ms": design.adjudication_ms, "adjudicated_input_sha256": adjudicated_digest.hexdigest(),
                "adjudicated_counts": dict(adjudicated_counts), "causal_input_sha256": causal_digest.hexdigest(),
            }} if freeze is None else {}),
        })
        differences: list[tuple[float, ...]] = []
        alternate_differences: list[tuple[float, ...]] = []
        for factor in (1.0, 1.5, 2.0):
            scaled = stress_costs(config, factor)
            arm = {}
            alternate = {}
            for name in ("candidate", "ema", "take-all"):
                source = ema if name == "ema" else cohort
                result = run_fold_arm(scaled, execution, _orders(source, name, fitted), name=name,
                                      diagnostics=capture_diagnostics)
                if capture_diagnostics and result.diagnostics is not None:
                    diagnostic_arms.append({"fold_id": fold.fold_id, "factor": factor, "arm": name,
                                            **asdict(result.diagnostics)})
                arm[name] = result.equity_curve
                if name == "candidate" and factor in (1.0, 1.5):
                    drawdowns.append(max_drawdown([equity for _, equity in result.equity_curve]))
                financial.append({
                    "fold_id": fold.fold_id, "factor": factor, "arm": name,
                    "trades": [asdict(trade) for trade in result.trades], "equity": result.equity_curve,
                    "markets": result.replayed_symbols, "skipped": result.skipped,
                    "requested_markets": plan.scope.markets, "replayed_markets": result.replayed_symbols,
                    "exclusions": {market: result.skipped.get(market, "outside_common_replay_scope")
                                   for market in plan.scope.markets if market not in result.replayed_symbols},
                    "funding_rates": result.funding_counts, "funding_prices": result.funding_price_counts,
                    "funding_price_amounts": result.funding_price_amounts,
                })
                if price_preapproved and factor in (1.0, 1.5):
                    pin = {"fold_id": fold.fold_id, "factor": factor, "arm": name}
                    try:
                        adjusted = reprice_fixed_path(execution, result)
                    except ResearchError as error:
                        if error.reason not in (
                            "funding_price_mode_unsupported", "funding_price_alternative_unavailable",
                            "funding_price_rate_unqualified", "funding_price_input_unavailable",
                        ):
                            raise
                        price_arms.append({**pin, "status": "INSUFFICIENT", "reason": error.reason})
                    else:
                        price_arms.append({**pin, "status": "AVAILABLE", **asdict(adjusted)})
                        alternate[name] = adjusted.equity
                        if name == "candidate":
                            alternate_drawdowns.append(max_drawdown([equity for _, equity in adjusted.equity]))
            arm["cash"] = list(cash_equity(config.initial_equity, span))
            financial.append({"fold_id": fold.fold_id, "factor": factor, "arm": "cash",
                              "trades": [], "equity": arm["cash"], "markets": list(plan.scope.markets),
                              "requested_markets": plan.scope.markets, "replayed_markets": tuple(execution.trade),
                              "exclusions": {market: "outside_common_replay_scope" for market in plan.scope.markets
                                             if market not in execution.trade}})
            if factor != 2:
                differences.extend(aligned_differences(span, arm["candidate"], arm[name]) for name in _CONTROLS)
                if len(alternate) == 3:
                    alternate["cash"] = tuple(arm["cash"])
                    alternate_differences.extend(
                        aligned_differences(span, alternate["candidate"], alternate[name]) for name in _CONTROLS
                    )
        portfolio.append(PairedFold(fold.fold_id, span.start, _FAMILY, tuple(zip(*differences, strict=True))))
        if len(alternate_differences) == len(_FAMILY):
            alternate_portfolio.append(PairedFold(
                fold.fold_id, span.start, _FAMILY, tuple(zip(*alternate_differences, strict=True)),
            ))
    if replay_denial is not None:
        return {
            "decision.json": {"status": "INSUFFICIENT", "reason": replay_denial},
            "folds.json": plan.model_dump(mode="json"), "coverage.json": embedded_audit, "power.json": power,
            "qualification.json": {"historical_coverage": [asdict(item) for item in coverage_evidence]},
            **({"fits.json": fit_evidence, "labels.json": [item.model_dump(mode="json") for item in membership]}
               if design.candidate is not None else {}),
        }
    inference: object
    sensitivity: dict[str, object]
    checks: tuple[QualificationCheck, ...] = ()
    realized_power: dict[str, object] = {"status": "INSUFFICIENT", "reason": "realized_inference_unavailable"}
    try:
        inferred = infer(portfolio, design.inference)
        blocked = binding_sensitivity_failures(inferred, design.inference)
        inference = asdict(inferred)
        sensitivity = {"status": "INSUFFICIENT" if blocked else "AVAILABLE", "failed_hypotheses": blocked}
        mdes, realized_power = realized_power_support(
            power, inferred, design.inference, target=design.target_power, effect=design.minimum_effect,
        )
        if mdes:
            checks = tuple(QualificationCheck(row.hypothesis_id, row.estimate, row.adjusted_p, row.lower, row.upper,
                                              design.minimum_effect, mdes[row.hypothesis_id])
                           for row in inferred.lengths[0].comparisons)
    except ResearchError as error:
        if error.reason not in _INFERENCE_UNSUPPORTED:
            raise
        inference = {"status": "INSUFFICIENT", "reason": error.reason}
        sensitivity = {"status": "INSUFFICIENT", "reason": error.reason}
    estimates = sum(
        counts.get(PriceSource.ESTIMATED_BAR_CLOSE.value, 0)
        for arm in financial if arm["factor"] != 2 and isinstance((counts := arm.get("funding_prices")), dict)
    )
    funding_sensitivity: dict[str, object] = {
        "status": "INSUFFICIENT" if estimates else "NOT_REQUIRED", "estimated_settlements": estimates,
        "reason": "estimated_funding_price_sensitivity_unregistered" if estimates else None,
    }
    alternate_supported = False
    if estimates and price_plan is not None:
        funding_sensitivity["registration"] = price_plan.model_dump(mode="json")
        funding_sensitivity["arms"] = price_arms
        if not price_preapproved:
            funding_sensitivity["reason"] = "funding_price_source_mismatch"
        elif len(alternate_portfolio) != len(portfolio):
            funding_sensitivity["reason"] = "funding_price_projection_incomplete"
        else:
            try:
                stress_inference, failed = adjudicate_price_sensitivity(
                    alternate_portfolio, design.inference, design.minimum_effect,
                )
            except ResearchError as error:
                if error.reason not in _INFERENCE_UNSUPPORTED:
                    raise
                funding_sensitivity["reason"] = error.reason
            else:
                alternate_supported = not failed
                funding_sensitivity.update(
                    status="AVAILABLE" if alternate_supported else "INSUFFICIENT",
                    reason=None if alternate_supported else "funding_price_binding_comparison",
                    failed_hypotheses=failed, inference=asdict(stress_inference),
                )
    highest_drawdown = max(drawdowns, default=0.)
    risk = design.qualification
    gates = GateEvidence(
        synthetic=snapshot.manifest.source.venue == "synthetic", frozen=freeze is not None,
        approval_sha256=None if freeze is None else freeze.sha256,
        coverage=reconciled_coverage(coverage_evidence, financial), controls=controls["status"] == "AVAILABLE",
        power=realized_power["status"] == "AVAILABLE",
        risk_veto=risk is not None and max(highest_drawdown, *alternate_drawdowns, 0.) > risk.max_drawdown,
        sensitivity=sensitivity["status"] == "AVAILABLE" and (not estimates or alternate_supported),
    )
    qualification = qualify(gates, checks, _FAMILY, alpha=design.inference.alpha)
    diagnostic_status = ("recorded" if all(row["status"] == "complete" for row in diagnostic_arms) else
                         "partial" if any(row["status"] in ("complete", "partial") for row in diagnostic_arms)
                         else "unavailable")
    return {
        **({"trade-diagnostics.json": {"schema_version": 1, "status": diagnostic_status, "arms": diagnostic_arms}}
           if capture_diagnostics else {}),
        "decisions.json": decisions_log, "financial.json": financial,
        "paired-returns.json": [asdict(fold) for fold in portfolio],
        "inference.json": inference, "power.json": power, "decision.json": asdict(qualification),
        "sensitivity.json": {"blocks": sensitivity, "funding_price": funding_sensitivity},
        "qualification.json": {"gates": asdict(gates), "checks": [asdict(check) for check in checks],
                               "controls": controls, "binding_candidate_max_drawdown": highest_drawdown,
                               "realized_power": realized_power,
                               "alternative_candidate_max_drawdown": max(alternate_drawdowns, default=None),
                               "historical_coverage": [asdict(item) for item in coverage_evidence]},
        "folds.json": plan.model_dump(mode="json"),
        "labels.json": [item.model_dump(mode="json") for item in membership],
        **({"fits.json": fit_evidence} if design.candidate is not None else {}),
        "coverage.json": embedded_audit,
    }


def _configured() -> Coordinator:
    try:
        root = Path(os.environ["DAEVAI_RESEARCH_ROOT"])
        path = Path(os.environ["DAEVAI_RESEARCH_REGISTRY"])
        policy = Path(os.environ["DAEVAI_RESEARCH_POLICY"])
        enrollment = Path(os.environ["DAEVAI_RESEARCH_DEPLOYMENT"])
        deployment_sha = os.environ["DAEVAI_RESEARCH_DEPLOYMENT_SHA256"]
        expected = os.environ["DAEVAI_RESEARCH_POLICY_SHA256"]
        root_id = os.environ["DAEVAI_RESEARCH_ROOT_ID"]
        quota = int(os.environ["DAEVAI_RESEARCH_QUOTA_BYTES"])
    except (KeyError, ValueError):
        raise ResearchError("coordinator_configuration") from None
    if not all(item.is_absolute() for item in (root, path, policy, enrollment)) or quota <= 0:
        raise ResearchError("coordinator_configuration")

    def active() -> ActivePolicy:
        try:
            with policy.open("rb") as stream:
                raw = stream.read(REGISTRATION_BYTES + 1)
        except OSError:
            raise ResearchError("scope_denied") from None
        if digest(raw) != expected:
            raise ResearchError("scope_denied")
        return decode(ActivePolicy, raw)

    def bound() -> None:
        check_deployment(enrollment, deployment_sha, path, root, root_id, quota)

    active()
    return Coordinator(Registry(path, check_binding=bound), root, root_id, active, quota_bytes=quota)


def _configured_postgres(identity: SourceIdentity) -> tuple[AsyncEngine, PostgresSource]:
    try:
        url = os.environ["DAEVAI_RESEARCH_DATABASE_URL"]
        revision = _SOURCE_REVISION.validate_python(os.environ["DAEVAI_RESEARCH_SOURCE_REVISION"], strict=True)
        engine = create_async_engine(url, poolclass=NullPool)
    except (KeyError, ArgumentError, ValidationError, ImportError):
        raise ResearchError("coordinator_configuration") from None
    source = PostgresSource(engine, identity, source_revision=revision)
    source.check_configured(identity)
    return engine, source


def _with_provider(coordinator: Coordinator, source: PostgresSource) -> Coordinator:
    return Coordinator(coordinator.registry, coordinator.root, coordinator.store.root_id,
                       coordinator.active_policy, quota_bytes=coordinator.store.quota_bytes,
                       clock=coordinator.clock, sources={source.identity: source})


async def _configured_snapshot(coordinator: Coordinator, grant_id: str, out: Path) -> SnapshotRef:
    grant = next((item for item in coordinator.active_policy().grants if item.grant_id == grant_id), None)
    if grant is None or grant.source.database is None:
        return await coordinator.snapshot(grant_id, out)
    if grant.purpose == "qualified_prospective":
        raise ResearchError("scope_denied")
    coordinator._lease(grant, "snapshot")
    engine, source = _configured_postgres(grant.source)
    try:
        return await _with_provider(coordinator, source).snapshot(grant_id, out)
    finally:
        await engine.dispose()


def _configured_frozen(coordinator: Coordinator, freeze_id: str, out: Path) -> RunRef:
    freeze = coordinator.registry.freeze(freeze_id)
    _, grant = coordinator._registration(freeze.registration_id)
    if (grant.source.database is None or grant.source.venue != "synthetic"
            or freeze.release_sha256 != _REPLAY_RELEASE):
        return coordinator.evaluate_frozen(freeze_id, out)
    coordinator._lease(grant, "evaluate-frozen")
    engine, source = _configured_postgres(grant.source)
    try:
        return _with_provider(coordinator, source).evaluate_frozen(freeze_id, out)
    finally:
        asyncio.run(engine.dispose())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    plan = actions.add_parser("plan")
    plan.add_argument("--registration", required=True)
    acquire = actions.add_parser("snapshot")
    acquire.add_argument("--grant", required=True)
    acquire.add_argument("--out", required=True, type=Path)
    recover = actions.add_parser("recover-snapshot")
    recover.add_argument("--grant", required=True)
    recover.add_argument("--acquisition", required=True)
    development = actions.add_parser("run-development")
    development.add_argument("--registration", required=True)
    development.add_argument("--trial", required=True)
    development.add_argument("--snapshot", required=True)
    development.add_argument("--out", required=True, type=Path)
    frozen = actions.add_parser("evaluate-frozen")
    frozen.add_argument("--freeze", required=True)
    frozen.add_argument("--out", required=True, type=Path)
    verification = actions.add_parser("verify")
    verification.add_argument("--registration", required=True)
    verification.add_argument("--run", required=True)
    recover_report = actions.add_parser("recover-report")
    recover_report.add_argument("--registration", required=True)
    interrupted = recover_report.add_mutually_exclusive_group(required=True)
    interrupted.add_argument("--run")
    interrupted.add_argument("--trial")
    legacy = actions.add_parser("account-legacy-report")
    legacy.add_argument("--registration", required=True)
    legacy.add_argument("--run", required=True)
    args = parser.parse_args(argv)
    try:
        coordinator = _configured()
        result: object
        if args.action == "plan":
            result = coordinator.plan(args.registration).model_dump(mode="json")
        elif args.action == "snapshot":
            result = asyncio.run(_configured_snapshot(coordinator, args.grant, args.out.absolute())).model_dump(mode="json")
        elif args.action == "recover-snapshot":
            result = coordinator.recover_snapshot(args.grant, args.acquisition).model_dump(mode="json")
        elif args.action == "run-development":
            result = asdict(coordinator.run_development(args.registration, args.trial, args.snapshot, args.out.absolute()))
        elif args.action == "evaluate-frozen":
            result = asdict(_configured_frozen(coordinator, args.freeze, args.out.absolute()))
        elif args.action == "recover-report":
            if args.trial is not None:
                run_id, state = coordinator.recover_trial(args.registration, args.trial)
            else:
                run_id, state = args.run, coordinator.recover_report(args.registration, args.run)
            result = {"run_id": run_id, "status": state}
        elif args.action == "account-legacy-report":
            result = {"run_id": args.run, "accounted_bytes": coordinator.account_legacy_report(args.registration, args.run)}
        else:
            result = coordinator.verify(args.registration, args.run)
        sys.stdout.buffer.write(canonical_json(result) + b"\n")
        return 0
    except ResearchError as error:
        print(error.reason, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
