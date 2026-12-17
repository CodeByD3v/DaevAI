"""Measure detailed phases on the retained disposable 519-symbol fixture."""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from sqlalchemy.engine import make_url

from backtest import data, metrics
from backtest.engine import LIQUIDATED, Backtester
from tools import backtest_report, run_backtest
from tools.backtest_intake import BoundRead, DatasetEvidence
from tools.benchmark_p1a import HOUR_MS, SHAPES, START, _symbols


def _attach_timer(stack, timings, target, attribute, label):
    original = getattr(target, attribute)
    if inspect.iscoroutinefunction(original):
        @wraps(original)
        async def measured_async(*args, **kwargs):
            start = perf_counter()
            try:
                return await original(*args, **kwargs)
            finally:
                timings[label] += perf_counter() - start

        stack.enter_context(patch.object(target, attribute, measured_async))
    else:
        @wraps(original)
        def measured(*args, **kwargs):
            start = perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                timings[label] += perf_counter() - start

        stack.enter_context(patch.object(target, attribute, measured))


def _attach_sensitivity_timer(stack, timings, counts):
    original = Backtester._close
    lines, first_line = inspect.getsourcelines(original)
    stress_start = first_line + next(i for i, line in enumerate(lines) if "movement = self._unrealized" in line)
    stress_end = first_line + next(i for i, line in enumerate(lines) if "self._trades.append(record)" in line)

    @wraps(original)
    def close(self, *args, **kwargs):
        if kwargs["reason"] != LIQUIDATED or kwargs.get("event") is None:
            return original(self, *args, **kwargs)
        previous = sys.gettrace()
        started = None

        def track_lines(frame, event, _value):
            nonlocal started
            if event == "line" and frame.f_lineno == stress_start:
                started = perf_counter()
            if event == "line" and frame.f_lineno == stress_end and started is not None:
                timings["sensitivity_at_liquidation"] += perf_counter() - started
                counts["instrumented_liquidations"] += 1
            return track_lines

        def trace_close(frame, event, _value):
            if event == "call" and frame.f_code is original.__code__:
                return track_lines
            return None

        try:
            sys.settrace(trace_close)
            return original(self, *args, **kwargs)
        finally:
            sys.settrace(previous)

    stack.enter_context(patch.object(Backtester, "_close", close))


def run(output: Path) -> dict[str, object]:
    url = make_url(os.environ["DATABASE_URL"])
    if (url.host, url.username, url.database) != ("127.0.0.1", "p1a_test", "p1a_perf"):
        raise ValueError("Use the seeded disposable p1a_perf database on loopback")
    count, bars, timeframe, hours = SHAPES["representative"]
    end = datetime.fromtimestamp((START + bars * hours * HOUR_MS) / 1000, UTC)
    args = run_backtest.build_parser().parse_args([
        "--start", "2025-01-01", "--end", end.date().isoformat(), "--timeframe", timeframe,
        "--symbols", ",".join(_symbols(count)), "--funding-mode", "strict", "--history-network", "mainnet",
        "--history-evidence", "representative", "--out", str(output),
    ])
    timings: defaultdict[str, float] = defaultdict(float)
    counts: Counter[str] = Counter()
    with ExitStack() as stack:
        for target, attribute, label in [
            (run_backtest, "load_evidence", "read_evidence"),
            (DatasetEvidence, "check_scope", "check_scope"),
            (DatasetEvidence, "check_connection", "check_configured_identity"),
            (BoundRead, "verify_identity", "check_connected_identity"),
            (DatasetEvidence, "verify_pins", "verify_pins"),
            (run_backtest, "load_research_bars", "trade_loader"),
            (data, "_load_complete_bars", "trade_sql_and_normalization"),
            (data, "_symbol_availability", "lifetime_metadata_read"),
            (run_backtest, "load_research_marks", "mark_loader"),
            (data, "qualify_marks", "mark_validation_and_alignment"),
            (run_backtest, "load_funding_history", "funding_load_and_normalization"),
            (run_backtest, "funding_qualification", "funding_qualification"),
            (run_backtest, "intake_scope", "calculate_intake_scope"),
            (run_backtest, "_fingerprint_inputs", "hash_all_input_rows"),
            (backtest_report, "_hash_mark_rows", "hash_mark_rows"),
            (run_backtest, "_replay", "replay_with_metrics"),
            (metrics, "liquidation_diagnostics", "metrics_liquidation_summary"),
            (backtest_report, "liquidation_diagnostics", "manifest_liquidation_summary"),
            (run_backtest, "make_manifest", "build_manifest"),
            (run_backtest, "publish_report", "publish_report"),
        ]:
            _attach_timer(stack, timings, target, attribute, label)
        _attach_sensitivity_timer(stack, timings, counts)
        started = perf_counter()
        if asyncio.run(run_backtest.run(args)):
            raise RuntimeError("Phase profile replay did not complete")
        timings["total"] = perf_counter() - started

    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset_pins_matched"] is True
    assert manifest["row_counts"]["mark_replayed_rows"] == count * bars
    assert counts["instrumented_liquidations"] == manifest["liquidation"]["liquidations"] > 0
    assert all(name not in sys.modules for name in ("paper.service", "storage.paper_store"))
    return {
        "symbols": count,
        "bars_per_symbol": bars,
        "mark_replayed_rows": count * bars,
        "instrumented_liquidations": counts["instrumented_liquidations"],
        "code_version": manifest["code_version"],
        "runtime": manifest["runtime"],
        "inputs_sha256": manifest["inputs_sha256"],
        "configuration_sha256": manifest["configuration_sha256"],
        "equity_sha256": manifest["artifacts"]["equity.csv"]["sha256"],
        "trades_sha256": manifest["artifacts"]["trades.csv"]["sha256"],
        "changed_main_runtime_modules_loaded": [],
        "seconds": dict(timings),
        "derived_seconds": {
            "trade_validation_filtering_and_orchestration": timings["trade_loader"]
            - timings["trade_sql_and_normalization"] - timings["lifetime_metadata_read"],
            "mark_sql_stream_normalization_and_window_planning": timings["mark_loader"]
            - timings["mark_validation_and_alignment"],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--evidence-out", type=Path, required=True)
    options = parser.parse_args()
    result = run(options.out)
    with options.evidence_out.open("x", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(result, indent=2) + "\n")
