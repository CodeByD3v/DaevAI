"""Profile a supervised, enrolled synthetic W10 pilot without official seed access."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import platform
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from functools import wraps
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from types import FrameType
from typing import Any
from unittest.mock import patch

import numpy as np

from research import control_artifacts, control_generator, controls, robustness
from research.limits import WorkerStorage, measure_module
from research.registry import Registry
from tools import benchmark_p1d

MODULE = "docs.engineering.evidence.p1d_inference_profile"
PROGRAMME_ID = "pilot-synthetic-controls-0"


@dataclass
class Timing:
    calls: int = 0
    wall_ns: int = 0
    cpu_ns: int = 0

    def record(self, wall: int, cpu: int) -> None:
        self.calls += 1
        self.wall_ns += perf_counter_ns() - wall
        self.cpu_ns += process_time_ns() - cpu


def measured(fn: Callable[..., Any], counter: Timing) -> Callable[..., Any]:
    @wraps(fn)
    def timed(*args: Any, **kwargs: Any) -> Any:
        wall, cpu = perf_counter_ns(), process_time_ns()
        try:
            return fn(*args, **kwargs)
        finally:
            counter.record(wall, cpu)

    return timed


def measured_rows(fn: Callable[..., Iterator[Any]], counter: Timing) -> Callable[..., Iterator[Any]]:
    @wraps(fn)
    def timed(*args: Any, **kwargs: Any) -> Iterator[Any]:
        rows = fn(*args, **kwargs)
        while True:
            wall, cpu = perf_counter_ns(), process_time_ns()
            try:
                row = next(rows)
            except StopIteration:
                return
            finally:
                counter.record(wall, cpu)
            yield row

    return timed


# Exclusive line probes within inference. The fixture requires every phase to
# be observed so that a changed implementation cannot silently omit a phase.
MARKERS = {
    "blocks = [_block_totals": "block_totals",
    "expectation = sum(": "conditional_expectation",
    "child_seed = ": "seed_derivation",
    "seed_prefix = ": "seed_derivation",
    "bit_generator = np.random.PCG64": "pcg64_initialization",
    "rng = np.random.Generator(bit_generator)": "generator_initialization",
    "rng = np.random.Generator(np.random.PCG64": "seed_plus_pcg64_initialization",
    "= rng.integers(": "index_generation",
    "schedule.update(": "index_hashing",
    "estimate += ": "block_aggregation",
    "= (estimate - expectation) / n": "centering",
    "raw = (1 + np.count_nonzero": "p_values",
    "adjusted = holm(": "holm",
    "np.sort(": "confidence_bounds",
}


def phase_lines() -> dict[int, str]:
    lines, start = inspect.getsourcelines(robustness.infer)
    return {
        start + i: phase
        for i, line in enumerate(lines)
        for token, phase in MARKERS.items()
        if token in line
    }


def line_timer(counters: dict[str, Timing]) -> Callable[..., Any]:
    code, markers = robustness.infer.__code__, phase_lines()

    def trace(frame: FrameType, _event: str, _arg: object) -> Callable[..., Any] | None:
        if frame.f_code is not code:
            return None
        current: Timing | None = None
        wall = cpu = 0

        def step(active: FrameType, event: str, _value: object) -> Callable[..., Any]:
            nonlocal current, wall, cpu
            if current is not None:
                current.record(wall, cpu)
            phase = markers.get(active.f_lineno) if event == "line" else None
            current = counters[phase] if phase else None
            if current is not None:
                wall, cpu = perf_counter_ns(), process_time_ns()
            return step

        return step

    return trace


def worker(ledger: Path) -> dict[str, object]:
    function_names = (
        (control_generator, "replication_dataset", "dataset_construction"),
        (control_generator, "_seal_series", "feature_sealing"),
        (control_generator, "_folds", "fold_planning"),
        (control_generator, "admit_labels", "label_admission"),
        (control_generator, "_permuted_fit", "permutation_and_fit"),
        (controls.ControlWork, "replay", "financial_replay"),
        (controls, "infer", "inference_total"),
        (control_artifacts, "verify_control_artifact", "semantic_verification"),
    )
    phases = {phase: Timing() for _, _, phase in function_names}
    phases.update({"sqlite_write_transaction": Timing(), "artifact_json": Timing(),
                   "seed_derivation": Timing(), "pcg64_initialization": Timing()})
    lines = {phase: Timing() for phase in phase_lines().values()}
    encode = control_generator.canonical_json
    write = Registry._write
    derive_seed = robustness.seed_for
    pcg64 = np.random.PCG64
    timed_seed = measured(derive_seed, phases["seed_derivation"])
    timed_pcg = measured(pcg64, phases["pcg64_initialization"])

    def artifact_json(value: object) -> bytes:
        if isinstance(value, dict) and value.get("schema_version") == "synthetic-control-replication.v3":
            wall, cpu = perf_counter_ns(), process_time_ns()
            result = encode(value)
            phases["artifact_json"].record(wall, cpu)
            return result
        return encode(value)

    @contextmanager
    def transaction(ledger: Registry) -> Iterator[object]:
        wall, cpu = perf_counter_ns(), process_time_ns()
        with write(ledger) as connection:
            yield connection
        phases["sqlite_write_transaction"].record(wall, cpu)

    with ExitStack() as stack:
        for obj, name, phase in function_names:
            wrap = measured_rows if phase == "label_admission" else measured
            stack.enter_context(patch.object(obj, name, wrap(getattr(obj, name), phases[phase])))
        stack.enter_context(patch.object(control_generator, "canonical_json", artifact_json))
        stack.enter_context(patch.object(Registry, "_write", transaction))
        stack.enter_context(patch.object(robustness, "seed_for", timed_seed))
        stack.enter_context(patch.object(np.random, "PCG64", timed_pcg))
        wall, cpu = perf_counter_ns(), process_time_ns()
        sys.settrace(line_timer(lines))
        try:
            result = benchmark_p1d.run_worker("stochastic-controls-pilot", ledger, PROGRAMME_ID)
        finally:
            sys.settrace(None)
        duration = {"wall_ns": perf_counter_ns() - wall, "cpu_ns": process_time_ns() - cpu}

    assert all(phases[name].calls > 0 for _, _, name in function_names)
    assert all(lines[name].calls > 0 for name in ("block_totals", "index_generation", "index_hashing",
                                                  "block_aggregation", "p_values", "confidence_bounds"))
    return {
        "duration": duration, "inclusive": {name: asdict(timing) for name, timing in phases.items()},
        "line_trace": {name: asdict(timing) for name, timing in lines.items()}, "pilot": result,
    }


def profile(output: Path) -> None:
    output.mkdir(parents=True)
    ledger = (output / "pilot.sqlite").absolute()
    scratch = (output / "scratch").absolute()
    scratch.mkdir()
    plan = control_generator.pilot_programme(benchmark_p1d.STOCHASTIC_SEED, PROGRAMME_ID)
    envelope = controls.engineering_envelope(
        (plan,), approval_ref="synthetic-inference-profiling", registry_bytes=32 << 20, transient_bytes=16 << 20,
    )
    Registry(ledger, max_bytes=envelope.registry_bytes).enroll_control_engineering(envelope)
    stdout = output / "worker.json"
    supervisor_cpu = process_time_ns()
    result = measure_module(
        MODULE, ("--ledger", str(ledger)), seconds=benchmark_p1d.WORKLOADS["stochastic-controls-pilot"][0],
        rss=benchmark_p1d.WORKLOADS["stochastic-controls-pilot"][1], directory=Path.cwd(),
        stdout=stdout, stderr=output / "worker.err", output_limit=128 << 10,
        storage=WorkerStorage(ledger, scratch, 32 << 20, 8 << 20, 8 << 20),
        kernel_tree_limit=sys.platform == "win32",
    )
    supervisor_cpu = process_time_ns() - supervisor_cpu
    summary = {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "python": sys.version, "platform": platform.platform(), "numpy": np.__version__,
        "threads": {name: os.environ.get(name) for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS",
                                                            "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")},
        "engineering_envelope": envelope.sha256, "supervisor": asdict(result),
        "supervisor_process_cpu_ns": supervisor_cpu,
        "worker": json.loads(stdout.read_bytes()) if result.state == "completed" else None,
    }
    (output / "profile.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if result.state != "completed":
        raise SystemExit(f"Synthetic profiling worker: {result.state}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--out", type=Path)
    command.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    if args.ledger is not None:
        print(json.dumps(worker(args.ledger), allow_nan=False))
    else:
        profile(args.out)
