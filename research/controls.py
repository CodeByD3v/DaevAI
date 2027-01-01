"""Fixed placebo counts, exact binomial operating characteristics and budgeting."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from math import comb, exp, fsum, lgamma, log, log1p
from random import Random
from time import monotonic, perf_counter
from typing import Annotated, Literal, Self, TypeVar

from pydantic import Field, model_validator

from backtest.models import BacktestConfig, BacktestResult
from research.contracts import Contract, Count, Hash, Identifier, ResearchError, Stamp
from research.limits import REPLAY_RSS, WorkerGuard
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.replay import ExecutionProjection, run_fold_arm
from research.robustness import BootstrapSpec, Inference, PairedFold, infer, seed_for
from strategy.base import TradeIntent

REPLICATIONS = 600
NULL_MAX = 44
EDGE_MIN = 454
POLICY: Literal["p1d-exact-binomial.v1"] = "p1d-exact-binomial.v1"
CONTROL_SCENARIOS = 9


class PolicyActivation(Contract):
    schema_version: Literal["daevai.research.control-policy.v1"] = "daevai.research.control-policy.v1"
    predecessor: Literal["empirical-at-nominal"] = "empirical-at-nominal"
    policy: Literal["p1d-exact-binomial.v1"] = POLICY
    approval_ref: Identifier
    approved_specification_sha256: Hash
    activated_ms: Stamp


class ControlScenario(Contract):
    scenario_id: Identifier
    kind: Literal["null", "alternative"]
    proof_sha256: Hash
    hypothesis_id: Identifier | None = None

    @model_validator(mode="after")
    def check_designation(self) -> Self:
        if (self.kind == "alternative") != (self.hypothesis_id is not None):
            raise ValueError("exactly alternative scenarios require a designated hypothesis")
        return self


class ControlProgramme(Contract):
    schema_version: Literal["daevai.research.control-programme.v2"] = "daevai.research.control-programme.v2"
    programme_id: Identifier
    activated_policy_sha256: Hash
    scenarios: Annotated[tuple[ControlScenario, ...], Field(min_length=CONTROL_SCENARIOS, max_length=CONTROL_SCENARIOS)]
    family: Annotated[tuple[Identifier, ...], Field(min_length=6, max_length=6)]
    seed: Stamp
    folds: Annotated[int, Field(ge=3, le=12)]
    budget_probe_sha256: Hash
    measured_replay_ms: Annotated[int, Field(gt=0)]
    measured_inference_ms: Annotated[int, Field(gt=0)]
    measured_bytes_per_replication: Count

    @model_validator(mode="after")
    def check_family(self) -> Self:
        nulls = [item for item in self.scenarios if item.kind == "null"]
        alternatives = [item.hypothesis_id for item in self.scenarios if item.kind == "alternative"]
        if (len({item.scenario_id for item in self.scenarios}) != CONTROL_SCENARIOS
                or len(nulls) != 3 or set(alternatives) != set(self.family) or len(set(self.family)) != 6):
            raise ValueError("initial programme needs three nulls and one alternative per hypothesis")
        return self

    @property
    def engine_calls(self) -> int:
        return CONTROL_SCENARIOS * REPLICATIONS * self.folds * 3 * 2

    @property
    def estimated_ms(self) -> int:
        return self.engine_calls * self.measured_replay_ms + CONTROL_SCENARIOS * REPLICATIONS * self.measured_inference_ms


class ProgrammeBudget(Contract):
    schema_version: Literal["daevai.research.control-budget.v2"] = "daevai.research.control-budget.v2"
    programme_sha256: Hash
    approval_ref: Identifier
    engine_calls: Count
    inference_calls: Count
    fit_calls: Count
    elapsed_ms: Stamp
    artifact_bytes: Stamp
    peak_rss_bytes: Annotated[int, Field(gt=0, le=REPLAY_RSS)]


class OfficialHostEnvelope(Contract):
    schema_version: Literal["daevai.research.control-host.v1"] = "daevai.research.control-host.v1"
    programme_id: Identifier
    programme_sha256: Hash
    budget_sha256: Hash
    runtime_sha256: Hash
    generator_proofs: tuple[Hash, ...]
    independent_review_ref: Identifier
    owner_approval_ref: Identifier
    execution_identity: Identifier
    supervisor_sha256: Hash
    schedule_sha256: Hash
    projected_elapsed_ms: Annotated[int, Field(gt=0)]
    projected_artifact_bytes: Annotated[int, Field(gt=0)]
    private_commit_bytes: Annotated[int, Field(gt=0)]
    registry_bytes: Annotated[int, Field(gt=0)]
    transient_bytes: Annotated[int, Field(gt=0)]


class EngineeringEnvelope(Contract):
    schema_version: Literal["daevai.research.control-engineering.v1"] = "daevai.research.control-engineering.v1"
    approval_ref: Identifier
    programmes: Annotated[tuple[tuple[Identifier, Hash], ...], Field(min_length=1, max_length=16)]
    generator_proofs: Annotated[tuple[Hash, ...], Field(min_length=CONTROL_SCENARIOS, max_length=CONTROL_SCENARIOS)]
    seed_namespace: Literal["pilot"] = "pilot"
    engine_calls: Count
    inference_calls: Count
    fit_calls: Count
    elapsed_ms: Stamp
    artifact_bytes: Stamp
    peak_rss_bytes: Annotated[int, Field(gt=0, le=REPLAY_RSS)]
    registry_bytes: Annotated[int, Field(gt=0)]
    transient_bytes: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def check_enrollment(self) -> Self:
        if (len({key for key, _ in self.programmes}) != len(self.programmes)
                or any(not key.startswith("pilot-") for key, _ in self.programmes)):
            raise ValueError("engineering enrollment requires distinct pilot programme IDs")
        return self


def engineering_envelope(
    programmes: tuple[ControlProgramme, ...], *, approval_ref: str, registry_bytes: int, transient_bytes: int,
) -> EngineeringEnvelope:
    """Prepare the bounded synthetic envelope for explicit enrollment by the coordinator."""
    count = len(programmes)
    if not count:
        raise ResearchError("control_pilot_unapproved")
    proofs = tuple(item.proof_sha256 for item in programmes[0].scenarios)
    if any(plan.folds != 3 or tuple(item.proof_sha256 for item in plan.scenarios) != proofs for plan in programmes):
        raise ResearchError("control_pilot_unapproved")
    return EngineeringEnvelope(approval_ref=approval_ref, programmes=tuple((p.programme_id, p.sha256) for p in programmes),
                               generator_proofs=proofs, engine_calls=162 * count, inference_calls=9 * count,
                               fit_calls=3 * count, elapsed_ms=180_000 * count, artifact_bytes=(32 << 20) * count,
                               peak_rss_bytes=512 << 20, registry_bytes=registry_bytes, transient_bytes=transient_bytes)


@dataclass(frozen=True, slots=True)
class ControlUsage:
    engine_calls: int
    inference_calls: int
    fit_calls: int
    elapsed_ms: int
    peak_rss_bytes: int
    artifact_bytes: int


class ControlWork:
    """Charge the actual financial and statistical entry points in one worker."""

    def __init__(self, budget: ProgrammeBudget) -> None:
        self.budget = budget
        self._start = monotonic()
        self._guard = WorkerGuard(budget.elapsed_ms / 1000, budget.peak_rss_bytes)
        self._engine_calls = self._inference_calls = self._fit_calls = self._artifact_bytes = 0

    @property
    def usage(self) -> ControlUsage:
        return ControlUsage(self._engine_calls, self._inference_calls, self._fit_calls,
                            int((monotonic() - self._start) * 1000), self._guard.peak_rss,
                            self._artifact_bytes)

    def check(self) -> None:
        self._guard.check()
        if self._guard.peak_rss > self.budget.peak_rss_bytes:
            raise ResearchError("worker_rss_limit")

    def replay(
        self, config: BacktestConfig, execution: ExecutionProjection, orders: Iterable[tuple[int, str, TradeIntent]],
        *, name: str,
    ) -> BacktestResult:
        self.check()
        if self._engine_calls >= self.budget.engine_calls:
            raise ResearchError("control_engine_budget")
        self._engine_calls += 1
        result = run_fold_arm(config, execution, orders, name=name, resource_check=self.check)
        self.check()
        return result

    def inference(self, folds: Sequence[PairedFold], spec: BootstrapSpec) -> Inference:
        self.check()
        if self._inference_calls >= self.budget.inference_calls:
            raise ResearchError("control_inference_budget")
        self._inference_calls += 1
        result = infer(folds, spec, resource_check=self.check)
        self.check()
        return result

    def retain(self, payload: bytes) -> bytes:
        self.check()
        if len(payload) > self.budget.artifact_bytes - self._artifact_bytes:
            raise ResearchError("control_artifact_budget")
        self._artifact_bytes += len(payload)
        return payload

    def start_fit(self) -> None:
        self.check()
        if self._fit_calls >= self.budget.fit_calls:
            raise ResearchError("control_fit_budget")
        self._fit_calls += 1


@dataclass(frozen=True, slots=True)
class Replication:
    index: int
    detected: bool | None


@dataclass(frozen=True, slots=True)
class Screen:
    accepted: bool
    detections: int
    count: int
    lower: float
    upper: float
    systematic_evidence: bool


def null_acceptance_probability(n: int, maximum: int, rate: Fraction) -> float:
    if not 1 <= n <= 2000 or not 0 <= maximum <= n or not 0 <= rate <= 1:
        raise ResearchError("invalid_binomial_design")
    a, b = rate.as_integer_ratio()
    integer = sum(comb(n, i) * a**i * (b - a)**(n - i) for i in range(maximum + 1))
    return float(Fraction(integer, b**n))


def _tail(n: int, k: int, rate: float, upper: bool) -> float:
    if rate == 0:
        return float(k == 0 if upper else True)
    if rate == 1:
        return float(True if upper else k == n)
    head, rest = log(rate), log1p(-rate)
    n_factorial = lgamma(n + 1)
    indices = range(k, n + 1) if upper else range(k + 1)
    return fsum(exp(n_factorial - lgamma(i + 1) - lgamma(n - i + 1) + i * head + (n - i) * rest)
                for i in indices)


def exact_binomial_limits(k: int, n: int, tail_error: float = .05) -> tuple[float, float]:
    if (type(k) is not int or type(n) is not int or not 0 <= k <= n <= 2000 or n == 0
            or not 0 < tail_error < .5):
        raise ResearchError("invalid_binomial_design")

    def limit(lower: bool) -> float:
        if (lower and k == 0) or (not lower and k == n):
            return 0.0 if lower else 1.0
        lo, hi = 0.0, 1.0
        for _ in range(54):
            mid = (lo + hi) / 2
            if (_tail(n, k, mid, lower) < tail_error) == lower:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    return limit(True), limit(False)


def screen(scenario: ControlScenario, replications: Sequence[Replication], *, activated: bool) -> Screen:
    if not activated:
        raise ResearchError("control_policy_unapproved")
    if len(replications) != REPLICATIONS or any(
            record.index != index or type(record.detected) is not bool for index, record in enumerate(replications)):
        raise ResearchError("control_incomplete")
    detections = sum(record.detected is True for record in replications)
    lower, upper = exact_binomial_limits(detections, REPLICATIONS)
    diagnostic_lower, diagnostic_upper = exact_binomial_limits(detections, REPLICATIONS, .05 / CONTROL_SCENARIOS)
    return Screen(
        detections <= NULL_MAX if scenario.kind == "null" else detections >= EDGE_MIN,
        detections, REPLICATIONS, lower, upper,
        diagnostic_lower > .10 if scenario.kind == "null" else diagnostic_upper < .70,
    )


def control_schedule_sha256(programme: ControlProgramme) -> str:
    """Commit the immutable schedule definition without deriving any replication seed."""
    return digest(canonical_json(("daevai.research.control-schedule.v1", programme.sha256, "control",
                                  programme.seed, REPLICATIONS, tuple(row.scenario_id for row in programme.scenarios))))


def run_controls(programme: ControlProgramme, registry: Registry) -> tuple[tuple[str, Screen], ...]:
    """Run only after durable enrollment and host qualification have admitted the programme."""
    with registry.control_worker():
        return _run_controls(programme, registry)


def _run_controls(programme: ControlProgramme, registry: Registry) -> tuple[tuple[str, Screen], ...]:
    from research.control_generator import generate

    key = programme.programme_id
    work = ControlWork(registry.begin_controls(programme))
    prior = ControlUsage(0, 0, 0, 0, 0, 0)
    completed = []
    try:
        for scenario in programme.scenarios:
            records = []
            name = scenario.scenario_id
            for index in range(REPLICATIONS):
                work.check()
                seed = registry.start_official_control_attempt(key, name, index)
                try:
                    result = generate(scenario, programme.folds, seed, work, replication=index)
                    artifact = work.retain(result.payload)
                    work.check()
                except ResearchError as error:
                    registry.complete_control_attempt(key, name, index, None,
                                                      usage=_difference(work.usage, prior), reason=error.reason)
                    raise
                used = work.usage
                registry.complete_control_attempt(key, name, index, result.detected,
                                                  usage=_difference(used, prior), artifact=artifact)
                prior = used
                records.append(Replication(index, result.detected))
            completed.append((scenario, records))
        registry.finish_controls(key, resource_check=work.check)
    except ResearchError as error:
        if (error.reason not in ("registry_unavailable", "registry_storage_limit")
                and registry.control_progress(key)["state"] not in ("FAILED", "COMPLETED", "INTERRUPTED")):
            registry.finish_controls(key, reason=error.reason)
        raise
    except BaseException:
        registry._interrupt_controls_locked(key)
        raise
    return tuple((scenario.scenario_id, screen(scenario, records, activated=True)) for scenario, records in completed)


def run_control_pilot(programme: ControlProgramme, registry: Registry) -> dict[str, object]:
    """Measure one separately named engineering attempt per scenario, without screening."""
    return _execute_pilot(programme, registry)


def _verify_generators(programme: ControlProgramme) -> None:
    from research.control_generator import FAMILY, NULLS, proof, runtime_identity

    enrolled = tuple((scenario.scenario_id, scenario.hypothesis_id) for scenario in programme.scenarios)
    expected = tuple((name, None) for name in NULLS) + tuple((name, name) for name in FAMILY)
    if programme.family != FAMILY or enrolled != expected:
        raise ResearchError("control_generator_unverified")
    runtime = runtime_identity()
    if any(scenario.proof_sha256
           != proof(scenario.scenario_id, scenario.hypothesis_id, programme.folds, source_runtime=runtime)
           for scenario in programme.scenarios):
        raise ResearchError("control_generator_unverified")


def _difference(after: ControlUsage, before: ControlUsage) -> ControlUsage:
    return ControlUsage(after.engine_calls - before.engine_calls, after.inference_calls - before.inference_calls,
                        after.fit_calls - before.fit_calls, after.elapsed_ms - before.elapsed_ms,
                        after.peak_rss_bytes, after.artifact_bytes - before.artifact_bytes)


def _execute_pilot(programme: ControlProgramme, registry: Registry) -> dict[str, object]:
    from research.control_generator import generate

    key = programme.programme_id
    reservation_started = perf_counter()
    work = ControlWork(registry.begin_control_pilot(programme))
    registry_ms = (perf_counter() - reservation_started) * 1000
    prior = ControlUsage(0, 0, 0, 0, 0, 0)
    evidence = []
    try:
        for scenario in programme.scenarios:
            name = scenario.scenario_id
            work.check()
            seed = seed_for(programme.seed, f"pilot-{name}", 0)
            saved_at = perf_counter()
            registry.log_control_attempt(key, name, 0, seed)
            registry_ms += (perf_counter() - saved_at) * 1000
            try:
                result = generate(scenario, programme.folds, seed, work)
                artifact = work.retain(result.payload)
                work.check()
            except ResearchError as error:
                registry.complete_control_attempt(key, name, 0, None,
                                                  usage=_difference(work.usage, prior), reason=error.reason)
                raise
            used = work.usage
            consumed = _difference(used, prior)
            saved_at = perf_counter()
            registry.complete_control_attempt(key, name, 0, result.detected, usage=consumed, artifact=artifact)
            retention_ms = (perf_counter() - saved_at) * 1000
            prior = used
            evidence.append({"scenario": name, "seed": f"{seed:064x}", "generation_ms": result.generation_ms,
                             "replay_ms": result.replay_ms, "inference_ms": result.inference_ms,
                             "fit_ms": result.fit_ms, "seal_ms": result.seal_ms,
                             "dataset_ms": result.dataset_ms, "admission_ms": result.admission_ms,
                             "artifact_transaction_ms": retention_ms,
                             "usage": asdict(consumed), "artifact_sha256": digest(artifact)})
        work.check()
        saved_at = perf_counter()
        registry.finish_controls(key, resource_check=work.check)
        terminal_validation_ms = (perf_counter() - saved_at) * 1000
    except ResearchError as error:
        if (error.reason not in ("registry_unavailable", "registry_storage_limit")
                and registry.control_progress(key)["state"] not in ("FAILED", "COMPLETED", "INTERRUPTED")):
            registry.finish_controls(key, reason=error.reason)
        raise
    except BaseException:
        registry.interrupt_controls(key)
        raise
    return {"programme": key, "progress": registry.control_progress(key),
            "registry_ms": registry_ms, "terminal_validation_ms": terminal_validation_ms,
            "usage": asdict(work.usage), "engineering": True, "scenarios": evidence}


T = TypeVar("T")


def random_entries(cohorts: Mapping[str, Sequence[T]], counts: Mapping[str, int], seed: int) -> tuple[T, ...]:
    """Select fixed counts by preregistered stratum without redrawing after fills."""
    if set(cohorts) != set(counts) or any(not 0 <= counts[key] <= len(values)
                                         for key, values in cohorts.items()):
        raise ResearchError("control_frequency_unavailable")
    rng = Random(seed)
    return tuple(cohorts[key][index] for key in sorted(cohorts)
                 for index in sorted(rng.sample(range(len(cohorts[key])), counts[key])))


def block_permute(rows: Sequence[tuple[T | None, ...]], length: int, seed: int) -> tuple[tuple[T | None, ...], ...]:
    """Permute whole time blocks within one admitted split and its support mask."""
    if type(length) is not int or not 1 <= length <= len(rows) or len({len(row) for row in rows}) != 1:
        raise ResearchError("invalid_placebo_blocks")
    groups: dict[tuple[tuple[bool, ...], ...], list[int]] = defaultdict(list)
    blocks = len(rows) // length
    for group in range(blocks):
        mask = tuple(tuple(value is None for value in row) for row in rows[group * length:(group + 1) * length])
        groups[mask].append(group)
    rng = Random(seed)
    result = list(rows)
    for indices in groups.values():
        shuffled = indices[:]
        rng.shuffle(shuffled)
        for target, source in zip(indices, shuffled, strict=True):
            result[target * length:(target + 1) * length] = rows[source * length:(source + 1) * length]
    return tuple(result)
