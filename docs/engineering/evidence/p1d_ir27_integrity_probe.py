"""Reproduce the IR27-10 engineering baseline or compare two synthetic pilot ledgers."""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
from hashlib import sha256
from pathlib import Path
from typing import Any

from research import control_generator
from research.controls import ControlWork, ProgrammeBudget
from research.robustness import seed_for

MASTER_SEED = 20261229


def baseline() -> dict[str, object]:
    """Run against the reviewed 0f3f11f checkout, using this probe outside that checkout."""
    programme = control_generator.pilot_programme(MASTER_SEED)
    scenario = next(row for row in programme.scenarios if row.scenario_id == "permuted-label")
    seed = seed_for(MASTER_SEED, "pilot-permuted-label", 0)
    plan_old: Any = control_generator._folds
    fit_old: Any = control_generator._permuted_fit
    plan = plan_old(3, scenario.proof_sha256, True)
    work = ControlWork(ProgrammeBudget(programme_sha256=programme.sha256, approval_ref="engineering-probe",
                                       engine_calls=18, inference_calls=1, fit_calls=3, elapsed_ms=180_000,
                                       artifact_bytes=1 << 20, peak_rss_bytes=512 << 20))
    first_volumes = [fit_old(plan, fold.fold_id, seed_for(seed, "fit", i), work)[1]["features"][0][0] + 15.
                     for i, fold in enumerate(plan.folds)]
    assert first_volumes == [13., 16., 14.]
    return {"master_seed": MASTER_SEED, "same_close": control_generator.BAR_MS, "first_volumes": first_volumes}


def read_pilot(path: Path) -> dict[str, tuple[str, bytes]]:
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        assert db.execute("SELECT state, reason FROM control_terminals_v1").fetchall() == [("COMPLETED", None)]
        assert db.execute("SELECT id FROM control_programmes").fetchall() == [("pilot-synthetic-controls",)]
        assert db.execute("SELECT COUNT(*), MAX(replication) FROM control_attempts").fetchone() == (9, 0)
        return {name: (sha, body) for name, sha, body in db.execute(
            "SELECT scenario_id, sha, body FROM control_result_artifacts_v1 ORDER BY scenario_id",
        )}


def compare(directory: Path, archive: Path) -> dict[str, object]:
    left, right = (read_pilot(directory / f"pilot-{i}.sqlite") for i in range(2))
    assert left == right and len(left) == 9
    evidence = {}
    archive_rows = {}
    for scenario, (sha, raw) in left.items():
        row = json.loads(raw)
        assert sha256(raw).hexdigest() == sha
        assert raw == json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        assert row["scenario"] == scenario and row["schema_version"] == "synthetic-control-replication.v3"
        archive_rows[scenario] = row
        evidence[scenario] = {
            "artifact_sha256": sha, "dataset_sha256": row["dataset_sha256"], "runtime_sha256": row["runtime_sha256"],
            "detected": row["detected"], "bytes": len(raw), "folds": row["commitments"],
        }
    archive.write_bytes(gzip.compress(json.dumps(archive_rows, sort_keys=True, separators=(",", ":")).encode(),
                                      mtime=0))
    return {"matched": len(left), "engineering_master_seed": MASTER_SEED, "official_attempts": 0,
            "canonical_bytes": sum(len(raw) for _, raw in left.values()), "scenarios": evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--pilots", type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.baseline:
        print(json.dumps(baseline()))
    elif args.pilots is not None and args.archive is not None:
        print(json.dumps(compare(args.pilots, args.archive), indent=2))
    else:
        parser.error("provide --baseline or both --pilots and --archive")
