"""Independent sample, centering and decision checks for W10 inference."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import replace
from math import ceil
from struct import pack

import numpy as np
import pytest
from numpy.typing import NDArray

from research import robustness
from research.contracts import BAR_MS, ResearchError
from research.reports import binding_sensitivity_failures
from research.robustness import BootstrapSpec, PairedFold, infer

Array = NDArray[np.float64]


def independent_draws(
    folds: Sequence[PairedFold], spec: BootstrapSpec, length: int,
) -> tuple[Array, Array, str]:
    """Use explicit no-wrap windows, independently encoded seed and start bytes."""
    matrix = [np.asarray(fold.rows, dtype=np.float64) for fold in folds]
    n = sum(map(len, matrix))
    observed = np.concatenate(matrix).sum(axis=0) / n
    expectation = np.zeros(len(spec.family))
    totals: list[tuple[Array, Array, int]] = []
    for rows in matrix:
        count, residual = divmod(len(rows), length)
        window_starts = range(len(rows) - length + 1)
        full = np.stack([rows[index:index + length].sum(axis=0) for index in window_starts])
        partial = np.stack([rows[index:index + residual].sum(axis=0) for index in window_starts])
        expectation += count * full.mean(axis=0) + partial.mean(axis=0)
        totals.append((full, partial, count))
    schedule = hashlib.sha256()
    draws = np.zeros((spec.resamples, len(spec.family)))
    for replicate in range(spec.resamples):
        encoded_seed = json.dumps(
            ["daevai.p1d.pcg64.v1", spec.seed, f"block-{length}", replicate], separators=(",", ":"),
        ).encode("ascii")
        rng = np.random.Generator(np.random.PCG64(int.from_bytes(hashlib.sha256(encoded_seed).digest())))
        selected = np.zeros(len(spec.family))
        for rows, (full, partial, count) in zip(matrix, totals, strict=True):
            has_residual = len(rows) % length != 0
            indices = rng.integers(len(full), size=count + int(has_residual), dtype=np.int64)
            schedule.update(pack(f"<{len(indices)}q", *indices))
            selected += full[indices[:count]].sum(axis=0)
            if has_residual:
                selected += partial[indices[-1]]
        draws[replicate] = (selected - expectation) / n
    return observed, draws, schedule.hexdigest()


def fixture(seed: int, width: int) -> tuple[PairedFold, ...]:
    names = tuple(f"h{column:02d}" for column in range(width))
    rng = np.random.default_rng(seed)
    folds = []
    for idx, count in enumerate((57, 59, 61)):
        first = rng.integers(-30, 33, size=count)
        # Binary-rational values avoid cancellation differences in explicit
        # versus prefix windows. The first two hypotheses are exact ties,
        # the third is perfectly correlated and scaled, the fourth is flat.
        tied = np.column_stack((first, first, 2 * first, np.zeros(count, dtype=np.int64)))
        rest = rng.integers(-31, 32, size=(count, width))
        matrix = np.concatenate((tied, rest), axis=1)[:, :width] / (1 << 16)
        folds.append(PairedFold(f"fold-{idx}", (idx * 82) * BAR_MS, names,
                                tuple(tuple(map(float, row)) for row in matrix)))
    return tuple(folds)


@pytest.mark.parametrize(("seed", "width", "resamples"), ((0, 1, 999), (2417, 6, 4999), (2**63 - 1, 48, 999)))
def test_all_registered_lengths_match_independent_windows(seed: int, width: int, resamples: int) -> None:
    folds = fixture(seed, width)
    spec = BootstrapSpec(family=folds[0].family, block_lengths=(4, 6, 8), resamples=resamples,
                         alpha=.05, seed=seed, plausibility_sha256="b" * 64)
    result = infer(folds, spec)
    rank = ceil((spec.resamples + 1) * (1 - spec.alpha / width)) - 1
    for item in result.lengths:
        observed, draws, index_sha = independent_draws(folds, spec, item.block_length)
        assert item.index_sha256 == index_sha
        assert tuple(row.hypothesis_id for row in item.comparisons) == spec.family
        expected_raw = (1 + (draws >= observed).sum(axis=0)) / (1 + spec.resamples)
        expected_holm = np.empty(width)
        maximum = 0.
        for rank_in_family, column in enumerate(sorted(range(width), key=lambda c: (expected_raw[c], spec.family[c]))):
            maximum = max(maximum, min(1., (width - rank_in_family) * expected_raw[column]))
            expected_holm[column] = maximum
        assert tuple(row.raw_p for row in item.comparisons) == tuple(expected_raw)
        assert tuple(row.adjusted_p for row in item.comparisons) == tuple(expected_holm)
        assert tuple(row.lower for row in item.comparisons) == tuple(observed - np.sort(draws, axis=0)[rank])
        assert tuple(row.upper for row in item.comparisons) == tuple(observed + np.sort(-draws, axis=0)[rank])
        if width > 3:
            assert item.comparisons[3].raw_p == 1.
            assert item.comparisons[3].lower == item.comparisons[3].upper == 0.


def test_probability_lattice_boundary_keeps_binding_sensitivity() -> None:
    base = fixture(1729, 1)
    folds = tuple(replace(fold, rows=tuple((row[0] + 34850 / (1 << 29),) for row in fold.rows)) for fold in base)
    spec = BootstrapSpec(family=folds[0].family, block_lengths=(4, 6, 8), resamples=999,
                         alpha=.05, seed=1729, plausibility_sha256="b" * 64)
    result = infer(folds, spec)
    independent = []
    for length in spec.block_lengths:
        observed, draws, _ = independent_draws(folds, spec, length)
        independent.append(float((1 + (draws >= observed).sum()) / (1 + spec.resamples)))
    assert [item.comparisons[0].adjusted_p for item in result.lengths] == independent
    assert independent[0:2] == [.05, .051]
    assert independent[2] < .05
    assert binding_sensitivity_failures(result, spec) == spec.family


def test_batch_bound_does_not_change_reduction_or_commitment(monkeypatch: pytest.MonkeyPatch) -> None:
    folds = fixture(2417, 6)
    spec = BootstrapSpec(family=folds[0].family, block_lengths=(4, 6, 8), resamples=999,
                         alpha=.05, seed=2417, plausibility_sha256="b" * 64)
    unrestricted = infer(folds, spec)
    monkeypatch.setattr(robustness, "_BATCH_WORK_BYTES", 1)
    assert infer(folds, spec) == unrestricted


def test_inference_rechecks_execution_budget_and_rejects_unsupported_work(monkeypatch: pytest.MonkeyPatch) -> None:
    folds = fixture(1729, 6)
    spec = BootstrapSpec(family=folds[0].family, block_lengths=(4, 6, 8), resamples=4999,
                         alpha=.05, seed=1729, plausibility_sha256="b" * 64)
    checks = 0

    def cancel() -> None:
        nonlocal checks
        checks += 1
        if checks == 5:
            raise ResearchError("fixture_cancelled")

    with pytest.raises(ResearchError, match="fixture_cancelled"):
        infer(folds, spec, resource_check=cancel)
    assert checks == 5
    with pytest.raises(ResearchError, match="insufficient_blocks"):
        infer(folds[:1], spec)
    monkeypatch.setattr(robustness, "MAX_RESAMPLED_VALUES", 1)
    with pytest.raises(ResearchError, match="inference_work_limit"):
        infer(folds, spec)
