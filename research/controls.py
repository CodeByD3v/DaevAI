"""Fixed placebo counts, exact binomial operating characteristics and budgeting."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import comb, exp, fsum, lgamma, log, log1p
from random import Random
from time import monotonic
from typing import Annotated, Literal, Self, TypeVar

from pydantic import Field, model_validator

from backtest.models import BacktestConfig, BacktestResult
from research.contracts import Contract, Count, Hash, Identifier, ResearchError, Stamp
from research.limits import REPLAY_RSS, WorkerGuard
from research.registry import Registry
from research.replay import ExecutionProjection, run_fold_arm
from research.robustness import BootstrapSpec, Inference, PairedFold, infer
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
        self._engine_calls = self._inference_calls = self._artifact_bytes = 0

    @property
    def usage(self) -> ControlUsage:
        return ControlUsage(self._engine_calls, self._inference_calls, 0,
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


def run_controls(programme: ControlProgramme, registry: Registry) -> tuple[tuple[str, Screen], ...]:
    """Admission for the full programme. Engineering pilots cannot enrol generators."""
    registry.check_control_budget(programme)
    raise ResearchError("control_generator_unverified")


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
