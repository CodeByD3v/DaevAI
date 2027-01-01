"""Recompute selected inference and chronology from a retained engineering archive."""

from __future__ import annotations

import argparse
import gzip
import json
from fractions import Fraction
from hashlib import sha256
from itertools import pairwise
from math import ceil, comb, sqrt
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np

from research.contracts import BAR_MS, ResearchError
from research.robustness import BootstrapSpec, PairedFold, infer

NULLS = {"random-entry", "permuted-label", "synthetic-null"}
FAMILY = tuple(f"{arm}-{cost}" for cost in ("base", "stress") for arm in ("cash", "ema", "take-all"))


def encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def decisions(archive: dict[str, Any]) -> dict[str, bool]:
    assert set(archive) == set(FAMILY) | NULLS
    result = {}
    for scenario, row in archive.items():
        assert row["schema_version"] == "synthetic-control-replication.v3" and row["replication"] == 0
        assert row["scenario"] == scenario
        inference = row["inference"]
        assert [item["block_length"] for item in inference["lengths"]] == [4, 6, 8]
        assert inference["resamples"] == 4999 and inference["alpha"] == .05
        adjusted_primary: dict[str, float] = {}
        for item in reversed(inference["lengths"]):
            comparisons = item["comparisons"]
            assert tuple(c["hypothesis_id"] for c in comparisons) == FAMILY
            running = 0.
            for rank, comparison in enumerate(sorted(comparisons, key=lambda c: (c["raw_p"], c["hypothesis_id"]))):
                running = max(running, min(1., (len(FAMILY) - rank) * comparison["raw_p"]))
                assert abs(running - comparison["adjusted_p"]) < 1e-12
                adjusted_primary[comparison["hypothesis_id"]] = running
        computed = (any(value <= .05 for value in adjusted_primary.values()) if scenario in NULLS
                    else adjusted_primary[scenario] <= .05)
        assert computed is row["detected"]
        result[scenario] = computed
    return result


def bootstrap_oracle(row: dict[str, Any]) -> list[dict[str, object]]:
    inference = row["inference"]
    series = [np.asarray(fold["rows"], dtype=np.float64) for fold in row["paired_returns"]]
    combined = np.concatenate(series, axis=0)
    n, width = combined.shape
    estimate = np.mean(combined, axis=0)
    result = []
    for item in inference["lengths"]:
        length = item["block_length"]
        assert all(len(data) % length == 0 for data in series)
        windows = [np.array([data[i:i + length] for i in range(len(data) - length + 1)]) for data in series]
        expected = sum((window.mean(axis=0).sum(axis=0) * (len(data) // length)
                        for window, data in zip(windows, series, strict=True)), np.zeros(width)) / n
        index_hash = sha256()
        draws = np.empty((inference["resamples"], width))
        for i in range(len(draws)):
            commitment = sha256(encode(("daevai.p1d.pcg64.v1", inference["seed"], f"block-{length}", i)))
            rng = np.random.Generator(np.random.PCG64(int(commitment.hexdigest(), 16)))
            selected = []
            for window, data in zip(windows, series, strict=True):
                index = rng.integers(0, len(window), size=len(data) // length, dtype=np.int64)
                index_hash.update(index.astype("<i8").tobytes())
                selected.append(window[index].reshape(-1, width))
            draws[i] = np.concatenate(selected).mean(axis=0) - expected
        assert index_hash.hexdigest() == item["index_sha256"]
        rank = ceil((len(draws) + 1) * (1 - inference["alpha"] / width)) - 1
        computations = {"raw_p": (1 + np.sum(draws >= estimate, axis=0)) / (len(draws) + 1),
                        "lower": estimate - np.sort(draws, axis=0)[rank],
                        "upper": estimate + np.sort(-draws, axis=0)[rank]}
        errors = {}
        for key, values in computations.items():
            errors[key] = max(abs(float(value) - saved[key])
                              for value, saved in zip(values, item["comparisons"], strict=True))
        assert max(errors.values()) < 1e-12
        result.append({"block_length": length, **errors})
    return result


def operating_points() -> dict[str, float]:
    result = {}
    for name, p, counts in (
        ("null_at_05", Fraction(1, 20), range(45)),
        ("null_at_10", Fraction(1, 10), range(45)),
        ("edge_at_80", Fraction(4, 5), range(454, 601)),
        ("edge_at_70", Fraction(7, 10), range(454, 601)),
    ):
        numerator, denominator = p.as_integer_ratio()
        exact = sum(comb(600, k) * numerator**k * (denominator - numerator)**(600 - k) for k in counts)
        result[name] = float(Fraction(exact, denominator**600))
    assert 3 * (1 - result["null_at_05"]) + 6 * (1 - result["edge_at_80"]) < .05
    assert max(result["null_at_10"], result["edge_at_70"]) < .025
    return result


def planning_truth() -> dict[str, dict[str, float]]:
    values = {}
    multiple = NormalDist().inv_cdf(1 - .05 / 6) + NormalDist().inv_cdf(.8)
    for label, stress, p in (("base", Fraction(1), .7523950761545333), ("stress", Fraction(3, 2), .765429636450141)):
        fee = stress / 1000
        entry = 100 * (1 + fee)
        quantity_per_equity = Fraction(1, 100) / (entry - 95)
        stop, win = (quantity_per_equity * (price - entry - fee * (entry + price))
                     for price in (95 * (1 - fee), 105))
        for comparator in ("cash", "ema", "take-all"):
            relative = comparator == "take-all"
            edge = .18014475297093951
            active_mean = edge * float(win - stop) if relative else p * float(win) + (1 - p) * float(stop)
            mean = active_mean / 4
            second = ((2 * edge + (.5 + edge)**2 + (.5 - edge)**2) * float((win - stop)**2) / 4
                      if relative else p * float(win**2) + (1 - p) * float(stop**2))
            gamma = []
            for lag in range(8):
                products = []
                for left in range(96 - lag):
                    right = left + lag
                    a, b = left % 8 in (2, 4), right % 8 in (2, 4)
                    if left // 8 != right // 8:
                        product = active_mean**2 * a * b
                    else:
                        product = second * a * b * (not relative or lag == 0)
                    products.append(product - mean * active_mean * (a + b) + mean**2)
                gamma.append(sum(products) / 96)
            variance = max(gamma[0], *(gamma[0] + 2 * sum((1 - lag / k) * gamma[lag] for lag in range(1, k))
                                       for k in (4, 6, 8)))
            mde = multiple * sqrt(variance / 288)
            assert abs(mean - mde) < 1e-14 and float((stop + win) / 8) < 0
            values[f"{comparator}-{label}"] = {
                "null_mean": 0. if relative else float((stop + win) / 8), "effect": mean,
                "planning_variance": variance, "mde": mde,
            }
    return values


def paired_dependence() -> dict[str, object]:
    """Perfectly correlated two-market returns with an independently known scale."""
    pattern = (0, 1, 1, 1, -1, -1, -1, 1)
    portfolio = tuple((value / 4096, 2 * value / 4096) for value in pattern * 12)
    family = ("market-a", "market-a-plus-b")
    folds = tuple(PairedFold(f"fold-{i}", i * 112 * BAR_MS, family, portfolio) for i in range(3))
    spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=999, alpha=.05,
                         seed=2109, plausibility_sha256="a" * 64)
    results = infer(folds, spec)
    for length in results.lengths:
        a, b = length.comparisons
        assert a.raw_p == b.raw_p
        assert a.estimate == 1 / (8 * 4096)
        assert (b.estimate, b.lower, b.upper) == (2 * a.estimate, 2 * a.lower, 2 * a.upper)

    zeros = tuple(PairedFold(row.fold_id, row.start_ms, family, ((0., 0.),) * len(row.rows)) for row in folds)
    for length in infer(zeros, spec).lengths:
        assert all((item.raw_p, item.adjusted_p, item.estimate, item.lower, item.upper) == (1., 1., 0., 0., 0.)
                   for item in length.comparisons)
    try:
        infer((), spec)
    except ResearchError as exc:
        assert exc.reason == "insufficient_blocks"
    else:
        raise AssertionError("zero-support inference unexpectedly succeeded")
    return {"paired_markets": 2, "observed_mean": 1 / (8 * 4096), "paired_scale": 2, "flat_p": 1.,
            "absent_support": "insufficient_blocks", "registered_lengths": spec.block_lengths}


def audit(path: Path) -> dict[str, object]:
    archive = json.loads(gzip.decompress(path.read_bytes()))
    recorded = decisions(archive)
    fitted = archive["permuted-label"]["fits"]
    features = [tuple(zip(fit["clocks"], fit["features"], strict=True)) for fit in fitted]
    for previous, later in pairwise(features):
        assert previous == later[:len(previous)]
    first_volumes = [fit["features"][0][0] + 15 for fit in fitted]
    return {"detections": recorded, "first_training_volumes": first_volumes,
            "exact_training_prefixes": True, "official_replications_used": 0,
            "operating_points": operating_points(), "planning_truth": planning_truth(),
            "paired_dependence": paired_dependence(),
            "recomputed_inference": {key: bootstrap_oracle(archive[key]) for key in ("cash-base", "permuted-label")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.archive), indent=2, allow_nan=False))
