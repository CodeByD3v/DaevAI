"""Coordinator-only P1-D entry points for enrolled offline research."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

from pydantic import Field

from backtest.models import BacktestConfig
from features.registry import FeatureProfile
from research.access import InputTracker, ReadLease, authorize, utc_ms
from research.contracts import (
    BAR_MS,
    REGISTRATION_BYTES,
    ActivePolicy,
    Contract,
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
    Span,
    Stamp,
    TrialPlan,
)
from research.datasets import DatasetStore, Scalar, SourceRow, VerifiedSnapshot
from research.folds import (
    FoldPlan,
    IndexedLabel,
    PlanningScope,
    admit_labels,
    plan_folds,
)
from research.manifest import canonical_json, decode, digest
from research.registry import Registry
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
from research.reports import GateEvidence, publish, qualify, verify
from research.robustness import (
    BootstrapSpec,
    PairedFold,
    aligned_differences,
    infer,
    plan_power,
)
from shared.models import Direction
from strategy.base import TradeIntent

_OUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_CONTROLS = ("cash", "ema", "take-all")
_FAMILY = tuple(f"{name}-{cost}" for cost in ("base", "stress") for name in _CONTROLS)
_FIXTURE_RELEASE = digest(canonical_json(("decision.json", "synthetic-frozen-release.v1")))
_REPLAY_RELEASE = digest(canonical_json(("decision.json", "synthetic-frozen-replay.v1")))


def runtime_identity() -> str:
    parts = {name: version(name) for name in ("numpy", "pydantic", "sqlalchemy", "asyncpg")}
    root = Path(__file__).resolve().parents[1]
    source = {}
    for folder in ("research", "features", "backtest", "strategy"):
        for file in (root / folder).glob("*.py"):
            source[f"{folder}/{file.name}"] = digest(file.read_bytes())
    return digest(canonical_json({"interpreter": sys.version, "requirements": parts, "source": source}))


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
    retention_assumption: Annotated[float, Field(gt=0, le=1)] = 1.0
    max_report_bytes: Annotated[int, Field(gt=0)]
    initial_equity: Annotated[float, Field(gt=0)] = 10_000.0
    risk_per_trade: Annotated[float, Field(gt=0, le=.5)] = .01
    leverage: Annotated[float, Field(ge=1)] = 3.0
    max_positions: Annotated[int, Field(gt=0)] = 10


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
    ) -> None:
        self.registry, self.root = registry, root
        self.active_policy, self.clock = active_policy, clock
        self.store = DatasetStore(registry, root, root_id, quota_bytes=quota_bytes, clock=clock)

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
        return plan_folds(record, PlanningScope(evaluation=lease.plan.evaluation, windows=lease.windows,
                                                markets=lease.plan.markets, timeframe=lease.plan.timeframe,
                                                development_end_ms=lease.grant.development_end_ms,
                                                frozen=lease.operation == "evaluate-frozen",
                                                protected=self.active_policy().protected,
                                                adjudication_ms=design.adjudication_ms))

    def plan(self, registration_id: str) -> FoldPlan:
        record, grant = self._registration(registration_id)
        lease = self._lease(grant, "plan")
        return self._plan(record, lease, self._design(record))

    async def snapshot(self, grant_id: str, out: Path) -> SnapshotRef:
        grant = next((item for item in self.active_policy().grants if item.grant_id == grant_id), None)
        if grant is None or (grant.purpose, grant.source.venue) != ("synthetic", "synthetic"):
            raise ResearchError("scope_denied")
        lease = self._lease(grant, "snapshot")
        return await self.store.extract(lease, _SyntheticSource(grant), out)

    def _output(self, path: Path) -> None:
        if path.parent != self.root or not _OUT.fullmatch(path.name) or os.path.lexists(path):
            raise ResearchError("invalid_report_output")

    def run_development(self, registration_id: str, trial_id: str, acquisition_id: str, out: Path) -> RunRef:
        self._output(out)
        record, grant = self._registration(registration_id)
        if (record.purpose, grant.source.venue) != ("synthetic", "synthetic"):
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
        if trial.kind != "candidate" or trial.units.evaluations != 9 * len(plan.folds) or trial.units.fits != 0:
            raise ResearchError("trial_work_mismatch")
        with self.registry.replay_worker():
            return self._run_development(record, trial, lease, reference, plan, spec, out)

    def _run_development(
        self, record: Registration, trial: TrialPlan, lease: ReadLease,
        reference: SnapshotRef, plan: FoldPlan, spec: StudyDesign, out: Path,
    ) -> RunRef:
        registration_id = record.registration_id
        attempt = self.registry.reserve(trial)
        try:
            with self.store.open_snapshot(lease, reference) as snapshot:
                outputs = _run_study(snapshot, plan, spec, self.root)
            self.registry.expose(attempt)
            semantic = {
                "registration_sha256": record.sha256, "study_design_sha256": spec.sha256,
                "snapshot_content_id": reference.content_id, "fold_plan_sha256": plan.sha256,
                "decision_sha256": digest(canonical_json(outputs["decisions.json"])),
                "execution_sha256": digest(canonical_json(outputs["financial.json"])),
                "evidence_class": record.purpose, "status": "RECORDED",
            }
            lease.recheck()
            manifest = publish(out, semantic, outputs, operation={
                "run_id": attempt, "trial_id": trial.trial_id, "utc_ms": self.clock(),
                "snapshot": reference.model_dump(mode="json"), "access_scope_sha256": lease.plan.sha256,
            }, max_bytes=spec.max_report_bytes)
            projection = str(manifest["projection_sha256"])
            self.registry.record_release(attempt, registration_id, lease.grant.requester, out.name, projection,
                                         digest(canonical_json(manifest)))
        except Exception as error:
            self.registry.finish(attempt, "ERROR", error.reason if isinstance(error, ResearchError) else "execution_error")
            raise
        self.registry.finish(attempt, "RECORDED")
        return RunRef(attempt, projection)

    def evaluate_frozen(self, freeze_id: str, out: Path) -> RunRef:
        """Consume an authorized synthetic freeze and publish only its enrolled release."""
        self._output(out)
        freeze = self.registry.freeze(freeze_id)
        record, grant = self._registration(freeze.registration_id)
        if grant.source.venue != "synthetic" or freeze.release_sha256 not in (_FIXTURE_RELEASE, _REPLAY_RELEASE):
            raise ResearchError("frozen_release_unapproved")
        lease = self._lease(grant, "evaluate-frozen")
        if freeze.release_sha256 == _REPLAY_RELEASE:
            return asyncio.run(self._evaluate_frozen_replay(record, freeze, lease, out))
        run_id = freeze.freeze_id
        with self.registry.frozen_access(lease, freeze) as enrolled:
            enrolled.require_payload()
            enrolled.track_source(InputTracker(complete=True))
        fields = {"status": "INSUFFICIENT", "reason": "synthetic_freeze_fixture",
                  "freeze_sha256": freeze.sha256}
        self.registry.require_frozen_clean(freeze)
        manifest = publish(out, {"registration_sha256": record.sha256, **fields},
                           {"decision.json": fields}, operation={"run_id": run_id, "utc_ms": self.clock()},
                           max_bytes=min(64 << 10, self.store.quota_bytes))
        projection = str(manifest["projection_sha256"])
        self.registry.record_release(run_id, record.registration_id, grant.requester, out.name, projection,
                                     digest(canonical_json(manifest)), frozen_grant_sha=freeze.grant_sha256)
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
        with self.registry.replay_worker(), self.registry.frozen_access(lease, freeze) as enrolled:
            async with self.store.capture_frozen(enrolled, _SyntheticSource(lease.grant), record.dataset_sha256) as snapshot:
                outputs = _run_study(snapshot, plan, spec, self.root)
                reference = snapshot.manifest.reference
        inference = outputs["inference.json"]
        fields = {"status": "RECORDED", "reason": "non_confirmatory_evidence",
                  "freeze_sha256": freeze.sha256, "folds": len(plan.folds),
                  "inference_status": "available" if isinstance(inference, dict) and "lengths" in inference
                  else "insufficient"}
        self.registry.require_frozen_clean(freeze)
        manifest = publish(
            out, {"registration_sha256": record.sha256, "dataset_content_id": reference.content_id, **fields},
            {"decision.json": fields}, operation={
                "run_id": freeze.freeze_id, "utc_ms": self.clock(),
                "snapshot": reference.model_dump(mode="json"), "access_scope_sha256": lease.plan.sha256,
            }, max_bytes=min(64 << 10, spec.max_report_bytes),
        )
        projection = str(manifest["projection_sha256"])
        self.registry.record_release(freeze.freeze_id, record.registration_id, lease.grant.requester, out.name,
                                     projection, digest(canonical_json(manifest)), frozen_grant_sha=freeze.grant_sha256)
        return RunRef(freeze.freeze_id, projection)

    def verify(self, registration_id: str, run_id: str) -> dict[str, object]:
        record, grant = self._registration(registration_id)
        if record.purpose == "qualified_prospective":
            freeze = self.registry.freeze(run_id)
            if freeze.registration_id != registration_id or freeze.release_sha256 not in (_FIXTURE_RELEASE, _REPLAY_RELEASE):
                raise ResearchError("scope_denied")
            self.registry.require_frozen_clean(freeze)
            self._lease(grant, "evaluate-frozen").recheck()
        else:
            self._lease(grant, "verify").recheck()
        path, expected, manifest_sha = self.registry.released_run(run_id, registration_id, grant.requester)
        if not _OUT.fullmatch(path):
            raise ResearchError("report_integrity")
        return verify(self.root / path, max_bytes=self.store.quota_bytes, expected_projection=expected,
                      expected_manifest=manifest_sha)


def _orders(records: tuple[DecisionRecord, ...], name: str) -> Iterator[tuple[int, str, TradeIntent]]:
    for row in records:
        if row.intent is None:
            continue
        if name == "candidate" and (row.cutoff_ms // BAR_MS) % 2:
            continue
        yield row.release_ms, row.symbol, row.intent


def _labels(snapshot: VerifiedSnapshot) -> Iterator[IndexedLabel]:
    for item in snapshot.rows():
        if item.family != "labels":
            continue
        yield IndexedLabel.model_validate({
            "label_id": item.record_id, "symbol": item.symbol, "decision_ms": item.event_ms,
            "execution_ms": item.payload[0], "endpoint_ms": item.payload[1], "available_ms": item.available_ms,
            "outcome": item.payload[2], "net_r": None if item.payload[3] is None else float(str(item.payload[3])),
        })


def _run_study(snapshot: VerifiedSnapshot, plan: FoldPlan, design: StudyDesign, private: Path) -> dict[str, object]:
    profile = FeatureProfile(design.profile_id, design.required_features, decision_lag_ms=plan.design.decision_lag_ms,
                             timing_evidence_ref=design.timing_evidence_ref)
    mark = plan.design.liquidation_source == "mark"
    config = BacktestConfig(timeframe="4h", liquidation_source=plan.design.liquidation_source, funding_mode="strict",
                            initial_equity=design.initial_equity, leverage=design.leverage,
                            max_positions=design.max_positions, risk_per_trade=design.risk_per_trade)
    portfolio: list[PairedFold] = []
    financial: list[dict[str, object]] = []
    decisions_log: list[dict[str, object]] = []
    for fold in plan.folds:
        span = fold.validation
        warm = span.start - plan.design.warmup_periods * BAR_MS
        funding_start = span.start - plan.design.funding_padding_ms
        funding_window = Span(start=funding_start, end=max(span.end + plan.design.funding_padding_ms, span.end + 1))
        execution = execution_projection(snapshot.rows(), plan.scope.markets, span, config,
                                         adjudication_ms=design.adjudication_ms, warmup_start_ms=warm,
                                         funding_window=funding_window)
        if not mark and execution.funding.strict != (config.funding_mode == "strict"):
            raise ResearchError("funding_coverage")

        def sealed(window: Span = span, begin: int = warm, funding: int = funding_start) -> Iterator[SealedDecisionInput]:
            return snapshot_decisions(snapshot, window, warmup_start_ms=begin, funding_start_ms=funding,
                                      profile=profile, private_root=private,
                                      expected_manifest=design.feature_manifest_sha256)

        cohort = tuple(decisions(sealed(), _FixturePolicy(), span))
        ema = tuple(decisions(sealed(), EmaReference(), span))
        decisions_log.append({"fold_id": fold.fold_id, "cohort": [asdict(item) for item in cohort],
                              "ema": [asdict(item) for item in ema]})
        differences: list[tuple[float, ...]] = []
        for factor in (1.0, 1.5, 2.0):
            scaled = stress_costs(config, factor)
            arm = {}
            for name in ("candidate", "ema", "take-all"):
                source = ema if name == "ema" else cohort
                result = run_fold_arm(scaled, execution, _orders(source, name), name=name)
                arm[name] = result.equity_curve
                financial.append({
                    "fold_id": fold.fold_id, "factor": factor, "arm": name,
                    "trades": [asdict(trade) for trade in result.trades], "equity": result.equity_curve,
                    "markets": result.replayed_symbols, "skipped": result.skipped,
                    "funding_rates": result.funding_counts, "funding_prices": result.funding_price_counts,
                    "funding_price_amounts": result.funding_price_amounts,
                })
            arm["cash"] = list(cash_equity(config.initial_equity, span))
            financial.append({"fold_id": fold.fold_id, "factor": factor, "arm": "cash",
                              "trades": [], "equity": arm["cash"], "markets": list(plan.scope.markets)})
            if factor != 2:
                differences.extend(aligned_differences(span, arm["candidate"], arm[name]) for name in _CONTROLS)
        portfolio.append(PairedFold(fold.fold_id, span.start, _FAMILY, tuple(zip(*differences, strict=True))))
    inference: object
    try:
        inference = asdict(infer(portfolio, design.inference))
    except ResearchError as error:
        inference = {"status": "INSUFFICIENT", "reason": error.reason}
    power: object
    try:
        if design.power_window is None:
            raise ResearchError("registered_power_window_missing")
        power = asdict(plan_power(
            portfolio, design.inference, effects=dict.fromkeys(_FAMILY, design.minimum_effect),
            target=design.target_power, holdout_start_ms=design.power_window.start,
            deadline_ms=design.power_window.end, retention=design.retention_assumption,
        ))
    except ResearchError as error:
        power = {"status": "INSUFFICIENT", "reason": error.reason}
    qualification = qualify(GateEvidence(True, False, None, True, False, False), (), _FAMILY, alpha=design.inference.alpha)
    return {
        "decisions.json": decisions_log, "financial.json": financial,
        "paired-returns.json": [asdict(fold) for fold in portfolio],
        "inference.json": inference, "power.json": power, "decision.json": asdict(qualification),
        "folds.json": plan.model_dump(mode="json"),
        "labels.json": [item.model_dump(mode="json") for item in admit_labels(plan, _labels(snapshot))],
        "coverage.json": snapshot.coverage(),
    }


def _configured() -> Coordinator:
    try:
        root = Path(os.environ["DAEVAI_RESEARCH_ROOT"])
        path = Path(os.environ["DAEVAI_RESEARCH_REGISTRY"])
        policy = Path(os.environ["DAEVAI_RESEARCH_POLICY"])
        expected = os.environ["DAEVAI_RESEARCH_POLICY_SHA256"]
        root_id = os.environ["DAEVAI_RESEARCH_ROOT_ID"]
        quota = int(os.environ["DAEVAI_RESEARCH_QUOTA_BYTES"])
    except (KeyError, ValueError):
        raise ResearchError("coordinator_configuration") from None
    if not all(item.is_absolute() for item in (root, path, policy)) or quota <= 0:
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

    active()
    return Coordinator(Registry(path), root, root_id, active, quota_bytes=quota)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    plan = actions.add_parser("plan")
    plan.add_argument("--registration", required=True)
    acquire = actions.add_parser("snapshot")
    acquire.add_argument("--grant", required=True)
    acquire.add_argument("--out", required=True, type=Path)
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
    args = parser.parse_args(argv)
    try:
        coordinator = _configured()
        result: object
        if args.action == "plan":
            result = coordinator.plan(args.registration).model_dump(mode="json")
        elif args.action == "snapshot":
            result = asyncio.run(coordinator.snapshot(args.grant, args.out.absolute())).model_dump(mode="json")
        elif args.action == "run-development":
            result = asdict(coordinator.run_development(args.registration, args.trial, args.snapshot, args.out.absolute()))
        elif args.action == "evaluate-frozen":
            result = asdict(coordinator.evaluate_frozen(args.freeze, args.out.absolute()))
        else:
            result = coordinator.verify(args.registration, args.run)
        sys.stdout.buffer.write(canonical_json(result) + b"\n")
        return 0
    except ResearchError as error:
        print(error.reason, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
