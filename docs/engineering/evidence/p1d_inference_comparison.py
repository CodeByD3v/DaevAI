"""Compare three enrolled cold pilots per revision using read-only synthetic ledgers."""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from statistics import median
from typing import Any
from unittest.mock import patch

import numpy as np

from research.robustness import BootstrapSpec, infer
from tests.test_p1d_inference_equivalence import Array, fixture, independent_draws

RUNTIME_PATHS = (
    ("proof",), ("runtime_sha256",), ("dataset_sha256",), ("fold_plan", "registration_sha256"),
    ("commitments", "[]", "decisions_sha256"),
)
REPEATS = 3


def artifacts(folder: Path) -> tuple[dict[str, str], dict[str, Any]]:
    database = (folder / "pilot-engineering.sqlite").absolute()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        sets = [
            db.execute(
                "SELECT scenario_id, sha, body FROM control_result_artifacts_v1"
                " WHERE programme_id=? AND replication=0 ORDER BY scenario_id",
                (f"pilot-synthetic-controls-{i}",),
            ).fetchall() for i in range(REPEATS)
        ]
    assert len(sets[0]) == 9 and all(items == sets[0] for items in sets[1:])
    assert all(sha256(body).hexdigest() == digest for _, digest, body in sets[0])
    return ({scenario: digest for scenario, digest, _ in sets[0]},
            {scenario: json.loads(body) for scenario, _, body in sets[0]})


def changes(old: Any, new: Any, counts: Counter[tuple[str, ...]], path: tuple[str, ...] = ()) -> None:
    if isinstance(old, dict):
        assert isinstance(new, dict) and old.keys() == new.keys(), path
        for key in old:
            changes(old[key], new[key], counts, (*path, key))
    elif isinstance(old, list):
        assert isinstance(new, list) and len(old) == len(new), path
        for left, right in zip(old, new, strict=True):
            changes(left, right, counts, (*path, "[]"))
    else:
        # Check strict JSON representations including float signed zeros.
        assert type(old) is type(new), path
        if json.dumps(old, allow_nan=False) != json.dumps(new, allow_nan=False):
            assert path in RUNTIME_PATHS, path
            counts[path] += 1


def benchmarks(folder: Path) -> dict[str, Any]:
    summary = json.loads((folder / "summary.json").read_bytes())
    pilots = [row for row in summary["workers"] if row["workload"] == "stochastic-controls-pilot"]
    inference = [row for row in summary["workers"] if row["workload"] == "inference"]
    assert len(pilots) == len(inference) == summary["repeats"] == REPEATS
    assert all(row["state"] == "completed" for row in summary["workers"])
    uses = [row["measurements"]["usage"] for row in pilots]
    peaks = ("peak_rss_bytes", "peak_tree_commit_bytes", "peak_registry_bytes",
             "peak_journal_bytes", "peak_scratch_bytes")
    for used in uses:
        assert (used["engine_calls"], used["inference_calls"], used["fit_calls"]) == (162, 9, 3)
    assert all(row["measurements"]["official_replications"] == 0 for row in pilots)
    return {
        "revision": summary["revision"], "python": summary["python"], "platform": summary["platform"],
        "standalone_inference_seconds": [row["elapsed_seconds"] for row in inference],
        "standalone_inference_compute_seconds": [row["measurements"]["inference_seconds"] for row in inference],
        "standalone_inference_sha256": [row["measurements"]["inference_sha256"] for row in inference],
        "pilot_engineering_seed": pilots[0]["measurements"]["master_seed"],
        "pilot_total_seconds": [row["elapsed_seconds"] for row in pilots],
        "pilot_inference_seconds": [sum(item["inference_ms"] for item in row["measurements"]["scenarios"]) / 1000
                                    for row in pilots],
        "pilot_terminal_seconds": [row["measurements"]["terminal_validation_ms"] / 1000 for row in pilots],
        "pilot_registry_bytes": [row["measurements"]["registry_bytes"] for row in pilots],
        "pilot_usage": uses, "pilot_supervisor_peaks": {key: [row[key] for row in pilots] for key in peaks},
    }


def centered_distributions() -> list[dict[str, object]]:
    """Check the full pre-sort distribution against independently sliced windows."""
    result = []
    original_sort = np.sort
    for seed, width, samples in ((0, 1, 999), (2417, 6, 4999), (2**63 - 1, 48, 999)):
        folds = fixture(seed, width)
        spec = BootstrapSpec(family=folds[0].family, block_lengths=(4, 6, 8), resamples=samples,
                             seed=seed, alpha=.05, plausibility_sha256="b" * 64)
        calls: list[Array] = []

        def keep_draws(values: Array, axis: int, rows: list[Array] = calls) -> Array:
            rows.append(values.copy())
            return original_sort(values, axis=axis)

        with patch("research.robustness.np.sort", side_effect=keep_draws):
            infer(folds, spec)
        assert len(calls) == len(spec.block_lengths) * 2
        for length, actual, opposite in zip(spec.block_lengths, calls[::2], calls[1::2], strict=True):
            _, independent, index_sha256 = independent_draws(folds, spec, length)
            np.testing.assert_array_equal(actual, independent)
            np.testing.assert_array_equal(opposite, -independent)
            result.append({
                "seed": seed, "width": width, "length": length, "draws": samples,
                "centered_sha256": sha256(actual.astype("<f8", copy=False).tobytes()).hexdigest(),
                "index_sha256": index_sha256, "maximum_absolute_delta": float(np.max(np.abs(actual - independent))),
            })
    return result


def compare(baseline: Path, optimized: Path, archive: Path) -> dict[str, object]:
    before, after = benchmarks(baseline), benchmarks(optimized)
    keys = ("python", "platform", "pilot_engineering_seed")
    assert all(before[key] == after[key] for key in keys)
    assert len(set(before["standalone_inference_sha256"] + after["standalone_inference_sha256"])) == 1
    old_hash, old = artifacts(baseline)
    new_hash, new = artifacts(optimized)
    assert old.keys() == new.keys()
    diffs: Counter[tuple[str, ...]] = Counter()
    for name, row in old.items():
        changes(row, new[name], diffs)
    assert diffs == {path: 27 if path[0] == "commitments" else 9 for path in RUNTIME_PATHS}
    assert all(old_hash[name] != new_hash[name] for name in old)
    schedule = {
        scenario: [item["index_sha256"] for item in row["inference"]["lengths"]] for scenario, row in new.items()
    }
    archive.write_bytes(gzip.compress(json.dumps(new, sort_keys=True, separators=(",", ":")).encode(), mtime=0))
    elapsed = 600 * max(after["pilot_total_seconds"])
    return {
        "baseline": before, "optimized": after,
        "speedup": {key: median(before[key]) / median(after[key])
                    for key in ("standalone_inference_seconds", "standalone_inference_compute_seconds",
                                "pilot_inference_seconds", "pilot_total_seconds")},
        "projected_600_times_slowest_pilot_seconds": elapsed, "margin_under_14400_seconds": 14_400 - elapsed,
        "runtime_pin_changes": {"/".join(path): count for path, count in diffs.items()},
        "canonical_artifact_sha256": {"baseline": old_hash, "optimized": new_hash},
        "runs_per_revision": REPEATS, "index_sha256": schedule,
        "centered_distributions": centered_distributions(),
        "matched_inference_artifacts_across_revisions": len(schedule),
        "official_replications": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("optimized", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.baseline, args.optimized, args.archive), indent=2, allow_nan=False))
