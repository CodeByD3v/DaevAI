"""Replay benchmark for a disposable, already migrated PostgreSQL database."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import functools
import inspect
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

import psutil  # type: ignore[import-untyped]
from sqlalchemy import event, text
from sqlalchemy.engine import Engine, make_url

ROOT = Path(__file__).resolve().parents[1]
HOUR_MS = 3_600_000
START = 1_735_689_600_000  # UTC 2025-01-01. All generated observations are synthetic.
SHAPES = {
    "small": (15, 720, "1h", 1),
    "scale15": (15, 2190, "4h", 4),
    "scale120": (120, 2190, "4h", 4),
    "representative": (519, 2190, "4h", 4),
    "stress": (817, 2190, "4h", 4),
}
VARIANTS = ("baseline", "trade", "mark")


def _worker(checkout: Path, telemetry: Path, arguments: list[str]) -> int:
    sys.path.insert(0, str(checkout))
    from tools import backtest_report, run_backtest

    phases: Counter[str] = Counter()
    queries: Counter[str] = Counter()
    rows: Counter[str] = Counter()
    process = psutil.Process()
    stop_sampling = threading.Event()
    peak_bytes = 0

    def sample_rss() -> None:
        nonlocal peak_bytes
        while True:
            info = process.memory_info()
            peak_bytes = max(peak_bytes, getattr(info, "peak_wset", info.rss))
            if stop_sampling.wait(.02):
                return

    @event.listens_for(Engine, "before_cursor_execute")
    def count_queries(conn, cursor, statement, parameters, context, executemany):
        queries["total"] += 1
        if "FROM mark_price_klines" in statement:
            queries["mark_selects"] += 1

    def measure(module: Any, name: str) -> None:
        original = getattr(module, name, None)
        if original is None:
            return

        def record(result: Any) -> None:
            if name == "load_research_marks":
                rows["mark_raw"] += sum(r["rows_read"] for r in result.coverage.values())
                rows["mark_matched"] += sum(map(len, result.matched.values()))
            elif name == "load_research_bars":
                rows["trade_qualified"] += sum(map(len, result.bars.values()))

        if inspect.iscoroutinefunction(original):
            @functools.wraps(original)
            async def timed_async(*args, **kwargs):
                start = time.perf_counter()
                try:
                    result = await original(*args, **kwargs)
                    record(result)
                    return result
                finally:
                    phases[name] += time.perf_counter() - start

            setattr(module, name, timed_async)
        else:
            @functools.wraps(original)
            def timed_sync(*args, **kwargs):
                start = time.perf_counter()
                try:
                    result = original(*args, **kwargs)
                    record(result)
                    return result
                finally:
                    phases[name] += time.perf_counter() - start

            setattr(module, name, timed_sync)

    for name in ("load_research_bars", "load_research_marks", "load_funding_history", "_replay", "make_manifest",
                 "_fingerprint_inputs", "publish_report"):
        measure(run_backtest, name)
    measure(backtest_report, "_hash_mark_rows")
    if "--trade-diagnostics" in arguments:
        from backtest.diagnostics import DiagnosticRecorder

        measure(DiagnosticRecorder, "finish")
        measure(backtest_report, "_write_diagnostics")
    start = time.perf_counter()
    sampler = threading.Thread(target=sample_rss)
    sampler.start()
    try:
        return asyncio.run(run_backtest.run(run_backtest.build_parser().parse_args(arguments)))
    finally:
        seconds = time.perf_counter() - start
        stop_sampling.set()
        sampler.join()
        info = process.memory_info()
        telemetry.write_text(json.dumps({
            "seconds": seconds, "phases_seconds": phases,
            "queries": queries, "loaded_rows": rows,
            "peak_rss_mib": max(peak_bytes, getattr(info, "peak_wset", info.rss)) / (1024 * 1024),
        }), encoding="utf-8")


def _symbols(count: int) -> list[str]:
    return [f"P1AB{index:04d}" for index in range(1, count + 1)]


async def _seed(url: str, shapes: list[str]) -> dict[str, str]:
    sys.path.insert(0, str(ROOT))
    from core.database import Database
    from storage.partitions import ensure_partitions_covering

    db = Database(url)
    await db.start()
    plans = {}
    try:
        async with db.session() as session:
            if await session.scalar(text("SELECT EXISTS (SELECT 1 FROM candles LIMIT 1)")):
                raise RuntimeError("Benchmark fixture requires an empty disposable database")
            for name, (count, bars, timeframe, hours) in (
                ("small", SHAPES["small"]),
                ("long", max((SHAPES[s] for s in shapes if s != "small"), default=(0, 2190, "4h", 4))),
            ):
                if (name == "small" and "small" not in shapes) or not count:
                    continue
                step = hours * HOUR_MS
                await ensure_partitions_covering(
                    session, table="candles", start_ms=START - 100 * step, end_ms=START + bars * step,
                )
                params = {"count": count, "bars": bars, "tf": timeframe, "start": START, "step": step}
                await session.execute(text("""
                    INSERT INTO candles (symbol, timeframe, open_time_ms, open, high, low, close, volume, quality)
                    SELECT 'P1AB' || lpad(s::text, 4, '0'), :tf,
                        CAST(:start AS bigint) + i * CAST(:step AS bigint),
                        mid, mid + 4, mid - 4, mid, 1000, 'COMPLETE'
                    FROM generate_series(1, CAST(:count AS integer)) s
                    CROSS JOIN generate_series(-100, CAST(:bars AS integer) - 1) i
                    CROSS JOIN LATERAL (SELECT 100 + 5 * sin(i / 11.0 + s % 9) AS mid) p
                """), params)
                await session.execute(text("""
                    INSERT INTO mark_price_klines (symbol, timeframe, open_time_ms, open, high, low, close)
                    SELECT symbol, timeframe, open_time_ms, open, high,
                        CASE WHEN (open_time_ms / CAST(:step AS bigint)) % 127 = 0 THEN 60 ELSE low END, close
                    FROM candles WHERE timeframe = :tf AND open_time_ms >= :start
                """), params)
            largest = max(SHAPES[s][0] for s in shapes)
            longest = max(SHAPES[s][1] * SHAPES[s][3] for s in shapes)
            await session.execute(text("""
                INSERT INTO funding_settlements (symbol, settlement_ms, rate, mark_price, source, observed_ms)
                SELECT 'P1AB' || lpad(s::text, 4, '0'),
                    CAST(:start AS bigint) + h * 3600000::bigint, .0001, 100,
                    'binance_fundingRate:mainnet', CAST(:start AS bigint) + h * 3600000::bigint
                FROM generate_series(1, CAST(:largest AS integer)) s
                CROSS JOIN generate_series(-16, CAST(:longest AS integer) + 16, 8) h
            """), {"start": START, "largest": largest, "longest": longest})
            for table in ("candles", "mark_price_klines", "funding_settlements"):
                await session.execute(text(f"ANALYZE {table}"))
            for tf in sorted({SHAPES[s][2] for s in shapes}):
                result = await session.execute(text("""
                    EXPLAIN (COSTS OFF)
                    SELECT scope.symbol, m.open_time_ms, m.open, m.high, m.low, m.close
                    FROM (VALUES ('P1AB0001'::varchar, 1735689600000::bigint, 1767225600000::bigint, 2191)) scope
                        (symbol, first_open, stop_open, row_limit)
                    CROSS JOIN LATERAL (
                        SELECT open_time_ms, open, high, low, close FROM mark_price_klines
                        WHERE symbol = scope.symbol AND timeframe = :tf
                          AND open_time_ms >= scope.first_open AND open_time_ms < scope.stop_open
                        ORDER BY open_time_ms LIMIT scope.row_limit
                    ) m ORDER BY scope.symbol, m.open_time_ms
                """), {"tf": tf})
                plans[tf] = "\n".join(result.scalars())
    finally:
        await db.stop()
    return plans


def _invoke(checkout: Path, root: Path, name: str, args: list[str], env: dict[str, str]) -> dict[str, Any]:
    telemetry = root / f"{name}.json"
    stdout = root / f"{name}.log"
    with stdout.open("w", encoding="utf-8") as log:
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--measure-worker", str(checkout), str(telemetry)]
        result = subprocess.run(
            [*command, *args], cwd=checkout, env=env, stdout=log, stderr=subprocess.STDOUT,
            check=False, timeout=180,
        )
    if result.returncode:
        raise RuntimeError(f"Benchmark process exited {result.returncode}. Output is in {stdout}")
    return json.loads(telemetry.read_text(encoding="utf-8"))


def _run_all(args: argparse.Namespace) -> None:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    url = make_url(env["DATABASE_URL"])
    if url.host != "127.0.0.1" or url.username != "p1a_test":
        raise ValueError("Use an empty disposable loopback PostgreSQL cluster with role p1a_test")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    evidence_root = output / "evidence"
    evidence_root.mkdir()
    env["DAEVAI_P1A_EVIDENCE_DIR"] = str(evidence_root)
    summary: dict[str, Any] = {"platform": sys.platform, "python": sys.version, "shapes": {}}
    summary["query_plans"] = asyncio.run(_seed(env["DATABASE_URL"], args.shapes))
    for shape in args.shapes:
        count, bars, tf, hours = SHAPES[shape]
        step = hours * HOUR_MS
        end = START + bars * step
        symbols = _symbols(count)
        evidence = {
            "dataset_id": f"p1a-benchmark-{shape}", "source_kind": "synthetic", "host": url.host,
            "port": url.port or 5432, "database": url.database, "server_ip": "127.0.0.1",
            "timeframe": tf, "universe": "all", "symbols": symbols,
            "authorized_start_ms": START - 100 * step, "authorized_end_ms_exclusive": end + 16 * HOUR_MS,
            "closed_through_ms": end, "attestation_ref": "benchmark-generated-synthetic",
        }
        record = evidence_root / f"{shape}.json"
        record.write_text(json.dumps(evidence), encoding="utf-8")
        common = [
            "--timeframe", tf, "--start", "2025-01-01", "--end",
            dt.datetime.fromtimestamp(end / 1000, dt.UTC).date().isoformat(),
            "--symbols", ",".join(symbols), "--funding-mode", "strict",
        ]
        mark = ["--history-network", "mainnet", "--history-evidence", shape]
        intake = output / f"{shape}-intake"
        _invoke(ROOT, output, f"{shape}-pin", [*common, *mark, "--intake", "--out", str(intake)], env)
        proposed = json.loads((intake / "manifest.json").read_text(encoding="utf-8"))
        for field in ("inputs_sha256", "intake_scope_sha256"):
            evidence[field] = proposed[field]
        record.write_text(json.dumps(evidence), encoding="utf-8")

        runs: dict[str, list[dict[str, Any]]] = {variant: [] for variant in VARIANTS}
        for repetition in range(args.repeats + 1):
            for index in range(len(VARIANTS)):
                variant = VARIANTS[(index + repetition) % len(VARIANTS)]
                name = f"{shape}-{variant}-{repetition}"
                flags = mark if variant == "mark" else ["--liquidation-source", "trade"] if variant == "trade" else []
                result = _invoke(args.baseline.resolve() if variant == "baseline" else ROOT, output, name,
                                 [*common, *flags, "--out", str(output / name)], env)
                if repetition:
                    runs[variant].append(result)
                summary["shapes"][shape] = {"symbols": count, "bars": bars, "runs": runs}
                (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
                print(f"{name} {result['seconds']:.2f} s {result['peak_rss_mib']:.1f} MiB", flush=True)
        summary["shapes"][shape]["medians"] = {
            name: {metric: median(run[metric] for run in values) for metric in ("seconds", "peak_rss_mib")}
            for name, values in runs.items()
        }
        (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


def main() -> int:
    if sys.argv[1:2] == ["--measure-worker"]:
        return _worker(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--shapes", nargs="+", choices=list(SHAPES), default=list(SHAPES))
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    _run_all(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
