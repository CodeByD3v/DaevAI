"""Run the P1-B acceptance matrix on the pinned synthetic P1-A fixture."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
from pathlib import Path
from statistics import median
from typing import Any

from sqlalchemy.engine import make_url

from tools.benchmark_p1a import HOUR_MS, ROOT, SHAPES, START, _invoke, _symbols

SHAPE_NAMES = ("small", "representative", "stress")
VARIANTS = ("baseline", "off", "on")


def _limits(shape: str, runs: dict[str, Any]) -> dict[str, Any]:
    times = {k: median(item["seconds"] for item in samples) for k, samples in runs.items()}
    rss = {k: max(item["peak_rss_mib"] for item in samples) for k, samples in runs.items()}
    delta = {k: rss[k] - rss["baseline"] for k in ("off", "on")}
    if shape == "small":
        checks = {"on_wall": times["on"] <= max(times["baseline"] * 1.15, times["baseline"] + .25)}
    else:
        on_wall, on_rss = (1.12, 64) if shape == "representative" else (1.15, 96)
        checks = {"off_wall": times["off"] <= times["baseline"] * 1.03, "off_rss": delta["off"] <= 16,
                  "on_wall": times["on"] <= times["baseline"] * on_wall, "on_rss": delta["on"] <= on_rss}
    return {"median_seconds": times, "max_rss_mib": rss, "extra_rss_mib": delta, "checks": checks}


def _report(path: Path, variant: str) -> dict[str, Any]:
    report = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    artifacts = report["artifacts"]
    stable = {key: report.get(key) for key in ("inputs_sha256", "intake_scope_sha256", "configuration_sha256",
                                             "research_scope_sha256")}
    if variant == "on":
        assert report["trade_diagnostics"]["status"] in ("complete", "partial"), report["trade_diagnostics"]
        names = ("trade_diagnostics.csv", "diagnostics.json")
        size = sum(artifacts[name]["size_bytes"] for name in names)
        assert size <= 1024 * 1024 + 1536 * report["trade_diagnostics"]["rows"]
        stable["diagnostic_artifacts"] = {name: artifacts.pop(name) for name in names}
        stable["diagnostic_trade_rows"] = report["trade_diagnostics"]["rows"]
    else:
        assert "trade_diagnostics" not in report
    return {**stable, "base_artifacts": artifacts}


def _save(path: Path, data: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _sample_worker(
    args: argparse.Namespace, env: dict[str, str], cell: dict[str, Any],
    arguments: list[str], name: str, variant: str,
) -> dict[str, Any]:
    path = args.out / name
    extra = ["--trade-diagnostics"] if variant == "on" else []
    sample = _invoke(args.baseline if variant == "baseline" else args.candidate, args.out, name,
                     [*arguments, *extra, "--out", str(path)], env)
    report = _report(path, variant)
    if variant == "on":
        current = (report.pop("diagnostic_artifacts"), report.pop("diagnostic_trade_rows"))
        prior = cell.get("diagnostic_report")
        assert prior is None or tuple(prior) == current
        cell["diagnostic_report"] = current
    comparable = (report, sample["queries"], sample["loaded_rows"])
    if "base_report" in cell:
        expected = (cell["base_report"], cell["query_counts"], cell["loaded_rows"])
        assert expected == comparable, (name, expected, comparable)
    cell["base_report"], cell["query_counts"], cell["loaded_rows"] = comparable
    print(f"{name} {sample['seconds']:.3f} s, {sample['peak_rss_mib']:.2f} MiB", flush=True)
    return sample


def _run(args: argparse.Namespace) -> None:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", DAEVAI_P1A_EVIDENCE_DIR=str(args.evidence.resolve()))
    url = make_url(env["DATABASE_URL"])
    if url.host != "127.0.0.1" or url.username != "p1a_test":
        raise ValueError("Use the disposable loopback PostgreSQL P1-A fixture with role p1a_test")
    args.out = args.out.resolve()
    args.candidate = args.candidate.resolve()
    args.baseline = args.baseline.resolve()
    output = args.out / "summary.json"
    metadata = {
        "platform": platform.platform(), "python": sys.version, "postgres": args.postgres,
        "baseline_sha": args.baseline_sha, "candidate_sha": args.candidate_sha,
    }
    continuation: dict[str, Any] | None
    if args.resume:
        summary = json.loads(output.read_text(encoding="utf-8"))
        if any(summary[key] != value for key, value in metadata.items()):
            raise ValueError("Use the same benchmark revision and runtime when resuming")
        continuations = summary.setdefault("continuations", [])
        continuation = {
            "resumed_at_utc": dt.datetime.now(dt.UTC).isoformat(),
            "prior_completed_samples": {key: len(cell["order"]) for key, cell in summary["cells"].items()},
            "additional_warmups": {},
        }
        continuations.append(continuation)
        suffix = f"-continuation-{len(continuations)}"
        _save(output, summary)
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        summary = {**metadata, "cells": {}}
        continuation = None
        suffix = ""
    for shape in args.shapes:
        count, bars, timeframe, hours = SHAPES[shape]
        end = START + bars * hours * HOUR_MS
        evidence = json.loads((args.evidence / f"{shape}.json").read_text(encoding="utf-8"))
        if (evidence["source_kind"], evidence["host"], evidence["port"], evidence["database"], evidence["symbols"]) != (
            "synthetic", url.host, url.port, url.database, _symbols(count),
        ):
            raise ValueError("Benchmark must use the generated P1-A synthetic evidence scope")
        common = ["--timeframe", timeframe, "--start", "2025-01-01", "--end",
                  dt.datetime.fromtimestamp(end / 1000, dt.UTC).date().isoformat(),
                  "--symbols", ",".join(_symbols(count)), "--funding-mode", "strict"]
        for mode in args.modes:
            flags = ["--liquidation-source", mode]
            if mode == "mark":
                flags += ["--history-network", "mainnet", "--history-evidence", shape]
            cell_key = f"{shape}-{mode}"
            worker_count = (args.repeats + 1) * len(VARIANTS)
            cell = summary["cells"].setdefault(
                cell_key, {"symbols": count, "bars_per_symbol": bars, "runs": {variant: [] for variant in VARIANTS},
                           "order": []},
            )
            runs = cell["runs"]
            already_measured = len(cell["order"])
            if already_measured > worker_count:
                raise ValueError(f"Existing cell {cell_key} has more samples than requested")
            arguments = [*common, *flags]
            if continuation is not None and 0 < already_measured < worker_count:
                warmups: list[dict[str, Any]] = []
                continuation["additional_warmups"][cell_key] = warmups
                for variant in VARIANTS:
                    name = f"{cell_key}-{variant}-warmup{suffix}"
                    warmups.append({"name": name, **_sample_worker(args, env, cell, arguments, name, variant)})
                    _save(output, summary)
            for index in range(args.repeats + 1):
                for offset in range(len(VARIANTS)):
                    if index * len(VARIANTS) + offset < already_measured:
                        continue
                    variant = VARIANTS[(offset + index) % len(VARIANTS)]
                    name = f"{cell_key}-{variant}-{index}{suffix}"
                    sample = _sample_worker(args, env, cell, arguments, name, variant)
                    cell["order"].append(name)
                    if index:
                        runs[variant].append(sample)
                    _save(output, summary)
            cell.update(_limits(shape, runs))
            _save(output, summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--baseline-sha", required=True)
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument("--postgres", required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--shapes", nargs="+", choices=SHAPE_NAMES, default=SHAPE_NAMES)
    parser.add_argument("--modes", nargs="+", choices=("trade", "mark"), default=("trade", "mark"))
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    _run(args)


if __name__ == "__main__":
    main()
