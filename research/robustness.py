"""Registered aligned portfolio inference and development-only power planning."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import accumulate, pairwise
from math import ceil, fsum, isfinite, sqrt
from statistics import NormalDist
from typing import Annotated, Self

import numpy as np
from numpy.typing import NDArray
from pydantic import Field, model_validator

from research.contracts import (
    BAR_MS,
    Contract,
    Hash,
    Identifier,
    ResearchError,
    Span,
    Stamp,
)
from research.limits import INFERENCE_RSS, INFERENCE_SECONDS, WorkerGuard
from research.manifest import canonical_json, digest

MAX_HYPOTHESES = 48
MAX_RESAMPLED_VALUES = 1_000_000_000
_NORMAL = NormalDist()
_Array = NDArray[np.float64]
_MAX_DRAWS_PER_BATCH = 128
_BATCH_WORK_BYTES = 2 << 20
_SEED_NAMESPACE = "daevai.p1d.pcg64.v1"


class BootstrapSpec(Contract):
    family: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_HYPOTHESES)]
    block_lengths: Annotated[tuple[Annotated[int, Field(gt=0)], ...], Field(min_length=1, max_length=3)]
    resamples: Annotated[int, Field(ge=999, le=9999)]
    alpha: Annotated[float, Field(gt=0, lt=1)]
    seed: Stamp
    plausibility_sha256: Hash

    @model_validator(mode="after")
    def check_design(self) -> Self:
        if len(set(self.family)) != len(self.family) or len(set(self.block_lengths)) != len(self.block_lengths):
            raise ValueError("repeated family or block length")
        return self


@dataclass(frozen=True, slots=True)
class PairedFold:
    fold_id: str
    start_ms: int
    family: tuple[str, ...]
    rows: tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True)
class Comparison:
    hypothesis_id: str
    estimate: float
    raw_p: float
    adjusted_p: float
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class LengthInference:
    block_length: int
    comparisons: tuple[Comparison, ...]
    index_sha256: str


@dataclass(frozen=True, slots=True)
class Inference:
    periods: int
    resamples: int
    alpha: float
    seed: int
    numpy_version: str
    lengths: tuple[LengthInference, ...]


def aligned_returns(window: Span, equity: Sequence[tuple[int, float]]) -> tuple[float, ...]:
    if window.start % BAR_MS or window.end % BAR_MS:
        raise ResearchError("unaligned_equity")
    clock = range(window.start, window.end + 1, BAR_MS)
    if len(clock) != len(equity) or any(
            type(stamp) is not int or stamp != expected for (stamp, _), expected in zip(equity, clock, strict=True)):
        raise ResearchError("unaligned_equity")
    if any(not isfinite(value) or value <= 0 for _, value in equity):
        raise ResearchError("invalid_equity")
    returns = tuple(after[1] / before[1] - 1 for before, after in pairwise(equity))
    if not all(map(isfinite, returns)):
        raise ResearchError("invalid_equity")
    return returns


def aligned_differences(
    window: Span, candidate: Sequence[tuple[int, float]], control: Sequence[tuple[int, float]],
) -> tuple[float, ...]:
    return tuple(a - b for a, b in zip(aligned_returns(window, candidate), aligned_returns(window, control),
                                       strict=True))


def holm(pvalues: Mapping[str, float]) -> dict[str, float]:
    family = len(pvalues)
    if not 1 <= family <= MAX_HYPOTHESES or any(not 0 <= value <= 1 for value in pvalues.values()):
        raise ResearchError("invalid_p_values")
    maximum = 0.0
    adjusted = {}
    for index, (key, probability) in enumerate(sorted(pvalues.items(), key=lambda item: (item[1], item[0]))):
        maximum = min(1.0, max(maximum, (family - index) * probability))
        adjusted[key] = maximum
    return adjusted


def _block_totals(values: _Array, length: int) -> tuple[_Array, _Array, _Array]:
    n, columns = values.shape
    if not 1 <= length <= n:
        raise ResearchError("insufficient_blocks")
    prefix = np.vstack((np.zeros((1, columns)), np.cumsum(values, axis=0, dtype=np.float64)))
    n_starts = n - length + 1
    starts = prefix[:n_starts]
    full = prefix[length:] - starts
    repeats, remainder = divmod(n, length)
    partial = prefix[remainder:remainder + n_starts] - starts
    total_expectation = repeats * full.mean(axis=0) + partial.mean(axis=0)
    if not np.all(np.isfinite(total_expectation)):
        raise ResearchError("nonfinite_inference")
    return full, partial, total_expectation


def conditional_block_mean(values: Sequence[float], length: int) -> float:
    _, _, expectation = _block_totals(np.asarray(values, dtype=np.float64).reshape(-1, 1), length)
    return float(expectation[0] / len(values))


def seed_for(seed: int, domain: str, replicate: int) -> int:
    return int(digest(canonical_json((_SEED_NAMESPACE, seed, domain, replicate))), 16)


def _fold_arrays(folds: Sequence[PairedFold], family: tuple[str, ...]) -> tuple[_Array, ...]:
    current_end = -1
    ids: set[str] = set()
    arrays: list[_Array] = []
    for fold in folds:
        if fold.family != family or any(len(row) != len(family) for row in fold.rows):
            raise ResearchError("missing_inference_family")
        if (fold.fold_id in ids or not fold.rows or fold.start_ms < current_end or fold.start_ms % BAR_MS):
            raise ResearchError("unaligned_equity")
        ids.add(fold.fold_id)
        current_end = fold.start_ms + len(fold.rows) * BAR_MS
        array = np.asarray(fold.rows, dtype=np.float64)
        if not np.all(np.isfinite(array)):
            raise ResearchError("nonfinite_inference")
        arrays.append(array)
    if not arrays:
        raise ResearchError("insufficient_blocks")
    return tuple(arrays)


def infer(
    folds: Sequence[PairedFold], spec: BootstrapSpec, *, resource_check: Callable[[], None] | None = None,
) -> Inference:
    guard = WorkerGuard(INFERENCE_SECONDS, INFERENCE_RSS, aggregate=resource_check)
    guard.check()
    spec = BootstrapSpec.model_validate(spec)
    n = sum(len(item.rows) for item in folds)
    m = len(spec.family)
    if n * m * spec.resamples * len(spec.block_lengths) > MAX_RESAMPLED_VALUES:
        raise ResearchError("inference_work_limit")
    data = _fold_arrays(folds, spec.family)
    rank = ceil((spec.resamples + 1) * (1 - spec.alpha / m))
    if rank > spec.resamples or 1 / (spec.resamples + 1) > spec.alpha / m:
        raise ResearchError("insufficient_resample_resolution")
    observed = sum((item.sum(axis=0) for item in data), np.zeros(m)) / n
    if not np.all(np.isfinite(observed)):
        raise ResearchError("nonfinite_inference")
    results: list[LengthInference] = []
    for length in spec.block_lengths:
        counts = [len(item) // length for item in data]
        if min(counts) < 4 or sum(counts) < 20:
            raise ResearchError("insufficient_blocks")
        blocks = [_block_totals(item, length) for item in data]
        expectation = sum((block[2] for block in blocks), np.zeros(m))
        sizes = [count + int(len(item) % length != 0) for count, item in zip(counts, data, strict=True)]
        draws = sum(sizes)
        offsets = tuple(accumulate(sizes, initial=0))[:-1]
        layouts = tuple(zip(blocks, counts, sizes, offsets, strict=True))
        # Account for the index matrix, one fold's gathered block totals and
        # the estimate/centering arrays. A wide fold may require one draw's
        # existing workspace by itself. Never go longer between guard calls.
        per_draw_bytes = 8 * (draws + (max(counts) + 4) * m)
        batch_size = max(1, min(_MAX_DRAWS_PER_BATCH, _BATCH_WORK_BYTES // per_draw_bytes))
        seed_prefix = canonical_json((_SEED_NAMESPACE, spec.seed, f"block-{length}"))[:-1] + b","
        centered = np.empty((spec.resamples, m), dtype=np.float64)
        schedule = hashlib.sha256()
        for first in range(0, spec.resamples, batch_size):
            guard.check()
            stop = min(first + batch_size, spec.resamples)
            starts = np.empty((stop - first, draws), dtype="<i8")
            for row, replicate in enumerate(range(first, stop)):
                # The prefix plus the decimal replicate is exactly the
                # canonical seed_for tuple, with a separate PCG64 per draw.
                child_seed = int.from_bytes(hashlib.sha256(seed_prefix + str(replicate).encode("ascii") + b"]").digest())
                bit_generator = np.random.PCG64(child_seed)
                rng = np.random.Generator(bit_generator)
                for (full, _, _), _, size, offset in layouts:
                    starts[row, offset:offset + size] = rng.integers(0, len(full), size=size, dtype=np.int64)
            # C order encodes replicate first, then fold and start, including
            # the residual start, in the same little-endian signed format.
            schedule.update(starts.data.cast("B"))
            estimate = np.zeros((stop - first, m))
            for (full, partial, _), count, size, offset in layouts:
                estimate += full[starts[:, offset:offset + count]].sum(axis=1)
                if size != count:
                    estimate += partial[starts[:, offset + count]]
            centered[first:stop] = (estimate - expectation) / n
        if not np.all(np.isfinite(centered)):
            raise ResearchError("nonfinite_inference")
        raw = (1 + np.count_nonzero(centered >= observed, axis=0)) / (spec.resamples + 1)
        raw_by_id = {key: float(value) for key, value in zip(spec.family, raw, strict=True)}
        adjusted = holm(raw_by_id)
        lower = observed - np.sort(centered, axis=0)[rank - 1]
        upper = observed + np.sort(-centered, axis=0)[rank - 1]
        comparisons = tuple(
            Comparison(key, float(observed[idx]), raw_by_id[key], adjusted[key], float(lower[idx]), float(upper[idx]))
            for idx, key in enumerate(spec.family)
        )
        results.append(LengthInference(length, comparisons, schedule.hexdigest()))
    guard.check()
    return Inference(n, spec.resamples, spec.alpha, spec.seed, np.__version__, tuple(results))


@dataclass(frozen=True, slots=True)
class Power:
    effective_periods: float
    mde: float
    required_periods: int
    gamma0: float
    variance: float


def power_for_variance(*, gamma0: float, variance: float, periods: int, comparisons: int,
                       alpha: float, target: float, effect: float) -> Power:
    if (not all(isfinite(x) and x > 0 for x in (gamma0, variance, effect))
            or not 0 < alpha < 1 or not .5 < target < 1
            or type(periods) is not int or periods <= 0 or not 1 <= comparisons <= MAX_HYPOTHESES):
        raise ResearchError("invalid_power_basis")
    plan_variance = max(gamma0, variance)
    try:
        z = _NORMAL.inv_cdf(1 - alpha / comparisons) + _NORMAL.inv_cdf(target)
        needed = plan_variance * (z / effect)**2
    except (OverflowError, ValueError):
        raise ResearchError("invalid_power_basis") from None
    if not isfinite(needed) or needed > (1 << 63) // BAR_MS:
        raise ResearchError("invalid_power_basis")
    return Power(min(periods, periods * gamma0 / plan_variance), z * sqrt(plan_variance / periods),
                 ceil(needed), gamma0, plan_variance)


@dataclass(frozen=True, slots=True)
class PowerPlan:
    comparisons: tuple[tuple[str, int, Power], ...]
    required_periods: int
    earliest_end_ms: int
    meets_deadline: bool


def plan_power(
    development: Sequence[PairedFold], spec: BootstrapSpec, *, effects: Mapping[str, float],
    target: float, holdout_start_ms: int, deadline_ms: int, retention: float,
) -> PowerPlan:
    if (not 0 < retention <= 1 or not 0 <= holdout_start_ms < deadline_ms
            or holdout_start_ms % BAR_MS or deadline_ms % BAR_MS
            or set(effects) != set(spec.family)):
        raise ResearchError("invalid_power_basis")
    arrays = _fold_arrays(development, spec.family)
    if any(fold.start_ms + len(fold.rows) * BAR_MS > holdout_start_ms for fold in development):
        raise ResearchError("power_uses_holdout")
    n = sum(map(len, arrays))
    by_length: list[tuple[str, int, Power]] = []
    required = 0
    for length in spec.block_lengths:
        counts = [len(item) // length for item in arrays]
        if min(counts) < 4 or sum(counts) < 20:
            raise ResearchError("insufficient_blocks")
        for column, name in enumerate(spec.family):
            deviations = [item[:, column] - item[:, column].mean() for item in arrays]
            gamma0 = fsum(float(np.dot(vector, vector)) for vector in deviations) / n
            variance = gamma0 + 2 * fsum(
                (1 - lag / length) * fsum(float(np.dot(vector[lag:], vector[:-lag])) for vector in deviations) / n
                for lag in range(1, length)
            )
            power = power_for_variance(gamma0=gamma0, variance=variance, periods=n, comparisons=len(spec.family),
                                       alpha=spec.alpha, target=target, effect=effects[name])
            by_length.append((name, length, power))
            required = max(required, power.required_periods, 20 * length)
    scheduled = required / retention
    if not isfinite(scheduled) or scheduled > ((1 << 63) - holdout_start_ms) // BAR_MS:
        raise ResearchError("invalid_power_basis")
    earliest = holdout_start_ms + ceil(scheduled) * BAR_MS
    return PowerPlan(tuple(by_length), required, earliest, earliest <= deadline_ms)
