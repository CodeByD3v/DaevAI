"""Reproduce the IR27-10 engineering baseline or compare two synthetic pilot ledgers."""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import subprocess
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import sleep
from typing import Any

import psutil  # type: ignore[import-untyped]

from research import control_generator
from research.controls import ControlWork, ProgrammeBudget
from research.limits import WorkerStorage, measure_module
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


def read_pilot(path: Path, programme_id: str = "pilot-synthetic-controls") -> dict[str, tuple[str, bytes]]:
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        assert db.execute("SELECT state, reason FROM control_terminals_v1 WHERE programme_id=?",
                          (programme_id,)).fetchall() == [("COMPLETED", None)]
        assert all(name.startswith("pilot-") for name, in db.execute("SELECT id FROM control_programmes"))
        assert db.execute("SELECT COUNT(*), MAX(replication) FROM control_attempts WHERE programme_id=?",
                          (programme_id,)).fetchone() == (9, 0)
        return {name: (sha, body) for name, sha, body in db.execute(
            "SELECT scenario_id, sha, body FROM control_result_artifacts_v1 WHERE programme_id=? ORDER BY scenario_id",
            (programme_id,),
        )}


def compare(directory: Path, archive: Path) -> dict[str, object]:
    shared = directory / "pilot-engineering.sqlite"
    if shared.is_file():
        left, right = (read_pilot(shared, f"pilot-synthetic-controls-{i}") for i in range(2))
    else:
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


def host_child(mode: str, database: Path) -> None:
    if mode == "commit":
        try:
            allocation = bytearray(112 << 20)
        except MemoryError:
            print("112 MiB allocation denied", flush=True)
            return
        raise AssertionError(f"Kernel accepted {len(allocation)} bytes")
    if mode == "timeout":
        descendant = subprocess.Popen([sys.executable, "-B", "-c", "from time import sleep; sleep(60)"])
        print(descendant.pid, flush=True)
        sleep(60)
        raise AssertionError("Timeout failed")
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("CREATE TABLE witness(value BLOB)")
        db.execute("INSERT INTO witness VALUES (zeroblob(2097152))")
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE witness SET value=randomblob(2097152)")
        print("uncommitted rollback journal", flush=True)
        sleep(60)
        raise AssertionError("Sampled rollback journal limit failed")


def exercise_host(directory: Path) -> dict[str, object]:
    directory.mkdir()
    scratch = directory / "scratch"
    scratch.mkdir()
    database = directory / "journal.sqlite"
    storage = WorkerStorage(database, scratch, 32 << 20, 1 << 20, 8 << 20)
    evidence = {}
    for mode, state in (("commit", "completed"), ("timeout", "timeout"), ("journal", "journal_storage_limit")):
        out = directory / (mode + ".txt")
        result = measure_module("docs.engineering.evidence.p1d_ir27_integrity_probe",
                                ("--child", mode, "--database", str(database)),
                                directory=Path.cwd(), stdout=out, stderr=out.with_suffix(".err"),
                                seconds=5 if mode == "timeout" else 30, rss=96 << 20,
                                kernel_tree_limit=True, storage=storage)
        assert result.state == state, (mode, result)
        assert result.peak_tree_commit_bytes is not None and result.peak_tree_commit_bytes > 0
        if mode == "commit":
            # Windows can report the denied request in its Job peak counter.
            assert out.read_text().strip() == "112 MiB allocation denied"
        elif mode == "timeout":
            assert result.peak_tree_commit_bytes <= 96 << 20
            assert not psutil.pid_exists(int(out.read_text().strip()))
        else:
            assert result.peak_tree_commit_bytes <= 96 << 20
            assert result.peak_journal_bytes > 1 << 20
            with sqlite3.connect(database) as db:
                assert db.execute("SELECT value=zeroblob(2097152) FROM witness").fetchone() == (1,)
        evidence[mode] = asdict(result)
    return {"native_job_commit_cap_bytes": 96 << 20, "requested_commit_bytes": 112 << 20,
            "sampled_rollback_journal_cap_bytes": 1 << 20, "descendant_terminated": True,
            "uncommitted_update_rolled_back": True, "exercises": evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--pilots", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--host", type=Path)
    parser.add_argument("--child", choices=("commit", "timeout", "journal"))
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    if args.baseline:
        print(json.dumps(baseline()))
    elif args.pilots is not None and args.archive is not None:
        print(json.dumps(compare(args.pilots, args.archive), indent=2))
    elif args.host is not None:
        print(json.dumps(exercise_host(args.host.resolve()), indent=2))
    elif args.child is not None and args.database is not None:
        host_child(args.child, args.database)
    else:
        parser.error("provide --baseline, --host, or both --pilots and --archive")
