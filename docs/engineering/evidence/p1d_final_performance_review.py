"""Match W10 synthetic engineering control timings across two exact Git archives."""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import sqlite3
import subprocess
import sys
import zipfile
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter

BASELINE = "376819de2b0a46c05878242b37e9683f902f7242"
CANDIDATE = "38bb11958c3ee505d7d993e4e021a990c39843d1"
ORDER = (BASELINE, CANDIDATE, CANDIDATE, BASELINE)
THREADS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
WORKER = """
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from tools.benchmark_p1d import run_matrix

revision, target = sys.argv[1:]
# An archive has no .git. Supply only the archive identity metadata collected
# before worker timing. All measuring and subprocess calls use original code.
original = subprocess.check_output

def use_archive_identity(args, *rest, **kwargs):
    if args == ["git", "rev-parse", "HEAD"]:
        return revision + "\\n"
    return original(args, *rest, **kwargs)

with patch.object(subprocess, "check_output", use_archive_identity):
    run_matrix(Path(target), ["stochastic-controls-pilot"], 1)
"""


def archive(source: Path, revision: str, out: Path) -> str:
    raw = subprocess.check_output(("git", "archive", "--format=zip", revision), cwd=source)
    with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
        bundle.extractall(out)
    return sha256(raw).hexdigest()


def evidence(ledger: Path) -> dict[str, object]:
    with sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        assert conn.execute("SELECT id FROM control_programmes").fetchall() == [("pilot-synthetic-controls-0",)]
        assert conn.execute("SELECT COUNT(*), min(replication), max(replication) FROM control_attempts").fetchone() == (9, 0, 0)
        return {
            name: json.loads(body)
            for name, body in conn.execute(
                "SELECT scenario_id, body FROM control_result_artifacts_v1 ORDER BY scenario_id"
            )
        }


def measures(row: dict, matrix_seconds: float) -> dict[str, object]:
    worker = row["workers"][0]
    assert worker["state"] == "completed" and worker["exit_code"] == 0
    detail = worker["measurements"]
    phases = detail["scenarios"]
    assert detail["official_replications"] == 0
    assert [detail["usage"][field] for field in ("engine_calls", "inference_calls", "fit_calls")] == [162, 9, 3]
    scalar = ("generation_ms", "dataset_ms", "inference_ms", "artifact_transaction_ms")
    listwise = ("admission_ms", "seal_ms", "fit_ms", "replay_ms")
    return {
        "revision": row["revision"],
        "matrix_seconds": matrix_seconds,
        "outer_seconds": worker["elapsed_seconds"],
        "internal_seconds": detail["elapsed_seconds"],
        "outside_internal_seconds": worker["elapsed_seconds"] - detail["elapsed_seconds"],
        "registry_ms": detail["registry_ms"],
        "terminal_validation_ms": detail["terminal_validation_ms"],
        **{key: sum(item[key] for item in phases) for key in scalar},
        **{key: sum(sum(item[key]) for item in phases) for key in listwise},
        "official_replications": 0,
        "scenario_seeds": {item["scenario"]: item["seed"] for item in phases},
        "max_rss_bytes": worker["peak_rss_bytes"],
        "max_worker_private_commit_bytes": worker["peak_tree_commit_bytes"],
        "environment": {"python": row["python"], "platform": row["platform"]},
    }


def matched(source: Path, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=False)
    trees = {revision: root / f"tree-{revision[:7]}" for revision in ORDER}
    archive_hashes = {rev: archive(source, rev, path) for rev, path in trees.items()}
    env = {**os.environ, **dict.fromkeys(THREADS, "1"), "PYTHONDONTWRITEBYTECODE": "1"}
    for var in ("PYTHONPATH", "PYTHONSTARTUP"):
        env.pop(var, None)
    measurements: list[dict] = []
    artifacts: list[dict] = []
    for sample, revision in enumerate(ORDER):
        dest = root / f"{sample + 1}-{revision[:7]}"
        start = perf_counter()
        subprocess.run((sys.executable, "-B", "-c", WORKER, revision, str(dest)),
                       cwd=trees[revision], env=env, check=True)
        row = json.loads((dest / "summary.json").read_bytes())
        assert row["revision"] == revision and len(row["workers"]) == 1
        measurements.append(measures(row, perf_counter() - start))
        artifacts.append(evidence(dest / "pilot-engineering.sqlite"))
    reference = artifacts[0]
    assert artifacts[3] == reference and artifacts[1] == artifacts[2] and len(reference) == 9
    assert all(row["scenario_seeds"] == measurements[0]["scenario_seeds"] for row in measurements)
    for sampled_artifacts in artifacts[1:]:
        assert sampled_artifacts.keys() == reference.keys()
        for name, result in sampled_artifacts.items():
            old = reference[name]
            assert result["inference"] == old["inference"]
            assert result["detected"] == old["detected"]
            assert result["paired_returns"] == old["paired_returns"]
            assert result["seed"] == old["seed"]
    length_count = sum(len(result["inference"]["lengths"]) for result in reference.values())
    assert length_count == 27
    metrics = ("matrix_seconds", "outer_seconds", "internal_seconds", "outside_internal_seconds", "registry_ms",
               "terminal_validation_ms", "generation_ms", "dataset_ms", "inference_ms", "artifact_transaction_ms",
               "admission_ms", "seal_ms", "fit_ms", "replay_ms")
    grouped = defaultdict(list)
    for row in measurements:
        grouped[row["revision"]].append(row)
    grouped_medians = {revision: {metric: median(row[metric] for row in rows) for metric in metrics}
                       for revision, rows in grouped.items()}
    result = {
        "host_processor": platform.processor(),
        "logical_processors": os.cpu_count(),
        "thread_environment": dict.fromkeys(THREADS, "1"),
        "archive_sha256": archive_hashes,
        "matched_inference_objects": len(reference),
        "matched_index_commitments": length_count,
        "matched_detection_results": len(reference),
        "matched_paired_returns": len(reference),
        "seed_domain": "pilot-synthetic-controls-0 only",
        "official_replications": 0,
        "records": measurements,
        "medians": grouped_medians,
        "candidate_delta_percent": {
            key: 100 * (grouped_medians[CANDIDATE][key] / grouped_medians[BASELINE][key] - 1.0)
            for key in metrics
        },
    }
    (root / "matched.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(json.dumps({"medians": grouped_medians, "candidate_delta_percent": result["candidate_delta_percent"]},
                     indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("out", type=Path)
    arguments = parser.parse_args()
    matched(arguments.repository.resolve(), arguments.out.resolve())
