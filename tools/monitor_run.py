"""
Standalone monitor for the Phase 1 24h unattended run (see
docs/ROADMAP.md, Phase 1 exit criteria). Run this alongside main.py,
pointed at the same log file, to get a periodic timestamped CSV record
instead of having to scroll through 24 hours of raw JSON logs by hand
afterward.

What it tracks, and why (see docs/ROADMAP.md for the full rationale):
  - memory_mb           : a slow climb over the run means something is
                           leaking (e.g. the CandleAggregator stale-bar
                           case that was fixed, or a future regression).
  - ws_connected /
    ws_disconnected      : disconnects are expected; what matters is
                           connects keep following them (recovery).
  - circuit_opened /
    circuit_closed        : should pair up -- an "opened" with no later
                           "closed" means a dependency never recovered.
  - scheduler_job_error  : caught-and-logged failures. Some are fine;
                           a steady stream from the same job is not.
  - rate_limited         : should stay near zero; a lot of these means
                           the token bucket is miscalibrated against
                           Binance's real weight budget.
  - tracebacks           : raw, unhandled exceptions. Should be zero,
                           always -- anything else is caught and logged
                           as one of the structured events above instead.
  - health_check_healthy : the periodic health snapshot main.py now logs
                           every 5 minutes (see main.py's
                           _periodic_health_logger). Should read True the
                           overwhelming majority of the time.

Usage (two terminals):

    # Terminal 1 -- the app itself, redirecting output to a log file
    python main.py > daevai.log 2>&1

    # Terminal 2 -- this monitor, watching that same file
    python tools/monitor_run.py --log daevai.log --out monitor_report.csv

Stop the monitor with Ctrl+C any time; it flushes what it has and prints
a final summary. It does not need to run for the full 24h in one sitting
-- restarting it just starts a fresh CSV unless --out points at an
existing file, in which case it appends.

Requires psutil (not part of the core app's requirements.txt -- this is
an ops/dev tool, not something DaevAI itself depends on):
    pip install psutil
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

try:
    import psutil  # type: ignore[import-untyped]
except ImportError:
    print(
        "This script needs psutil for memory sampling: pip install psutil",
        file=sys.stderr,
    )
    sys.exit(1)

CSV_FIELDS = [
    "timestamp",
    "elapsed_minutes",
    "memory_mb",
    "cpu_percent",
    "ws_connected",
    "ws_disconnected",
    "circuit_opened",
    "circuit_closed",
    "scheduler_job_error",
    "rate_limited",
    "tracebacks",
    "health_check_count",
    "health_check_healthy_count",
    "status",
]


@dataclass
class _IntervalCounts:
    """Accumulates event counts since the last CSV row was written."""

    ws_connected: int = 0
    ws_disconnected: int = 0
    circuit_opened: int = 0
    circuit_closed: int = 0
    scheduler_job_error: int = 0
    rate_limited: int = 0
    tracebacks: int = 0
    health_check_count: int = 0
    health_check_healthy_count: int = 0

    def reset(self) -> None:
        for key in self.__dataclass_fields__:
            setattr(self, key, 0)


# Structlog event names this script watches for -- see the modules that
# emit them if these ever get renamed: market/websocket.py,
# core/resilience.py, core/scheduler.py, market/rest_client.py, main.py.
_EVENT_COUNTERS = {
    "ws.connected": "ws_connected",
    "ws.disconnected": "ws_disconnected",
    "circuit_breaker.opened": "circuit_opened",
    "circuit_breaker.closed": "circuit_closed",
    "scheduler.job_error": "scheduler_job_error",
    "binance_rest.rate_limited": "rate_limited",
}


def choose_process(candidates: list) -> psutil.Process | None:
    """Pick the process to sample from those whose command line mentions main.py.

    One match: that one. On Windows a venv's ``python.exe`` is a small
    launcher that starts the real interpreter as a CHILD process, so
    ``python main.py`` shows up twice (launcher and child). The child is
    the one holding the memory, so when exactly one candidate has another
    candidate as its parent, that is the one. Anything else is ambiguous
    -> None (the caller asks for --pid).
    """
    if len(candidates) == 1:
        return candidates[0]
    pids = {p.pid for p in candidates}
    children = []
    for proc in candidates:
        try:
            if proc.ppid() in pids:
                children.append(proc)
        except Exception:  # noqa: BLE001, S112 - process vanished/denied: just not a pick
            continue
    return children[0] if len(children) == 1 else None


def _find_main_py_process() -> psutil.Process | None:
    """Best-effort: locate the running `python main.py` process by
    scanning command lines. Returns None if not found (or ambiguous),
    in which case memory sampling is skipped but log-based monitoring
    continues -- one missing signal shouldn't stop the other."""
    candidates = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if any("main.py" in part for part in cmdline):
            candidates.append(proc)

    chosen = choose_process(candidates)
    if chosen is not None:
        return chosen
    if len(candidates) > 1:
        print(
            f"Warning: found {len(candidates)} processes matching 'main.py', "
            f"skipping memory sampling. Pass --pid explicitly to disambiguate.",
            file=sys.stderr,
        )
    return None


def _process_log_line(raw_line: str, counts: _IntervalCounts) -> None:
    """Update `counts` in place based on one new line of log output.
    Handles both structlog JSON lines and raw (non-JSON) traceback text
    that ends up in the same file via `main.py > daevai.log 2>&1`."""
    stripped = raw_line.strip()
    if not stripped:
        return

    if "Traceback (most recent call last)" in stripped:
        counts.tracebacks += 1
        return

    try:
        record = json.loads(stripped)
    except json.JSONDecodeError:
        return  # part of a multi-line traceback body, or non-JSON noise

    event = record.get("event")
    if event in _EVENT_COUNTERS:
        setattr(counts, _EVENT_COUNTERS[event], getattr(counts, _EVENT_COUNTERS[event]) + 1)
    elif event == "daevai.health_check":
        counts.health_check_count += 1
        if record.get("healthy"):
            counts.health_check_healthy_count += 1


def _tail_new_lines(log_path: Path, position: int) -> tuple[list[str], int]:
    """Read whatever's new in the log file since `position`. Returns the
    new lines and the updated file position."""
    if not log_path.exists():
        return [], position
    with log_path.open("r", encoding="utf-8", errors="replace") as f:
        f.seek(position)
        lines = f.readlines()
        new_position = f.tell()
    return lines, new_position


def _sample_memory_cpu(proc: psutil.Process | None) -> tuple[float | None, float | None]:
    if proc is None:
        return None, None
    try:
        mem_mb = proc.memory_info().rss / (1024 * 1024)
        cpu_pct = proc.cpu_percent(interval=None)
        return round(mem_mb, 1), round(cpu_pct, 1)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None, None


def _status_for_row(counts: _IntervalCounts) -> str:
    """A quick eyeball verdict for this interval -- doesn't replace
    reading the CSV, but makes the live console output scannable."""
    if counts.tracebacks > 0:
        return "FAIL: unhandled traceback"
    if counts.circuit_opened > counts.circuit_closed:
        return "WATCH: circuit breaker opened without closing"
    if counts.ws_disconnected > 0 and counts.ws_connected == 0:
        return "WATCH: disconnect with no reconnect yet"
    if counts.health_check_count > 0 and counts.health_check_healthy_count < counts.health_check_count:
        return "WATCH: unhealthy health_check reported"
    return "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, default=Path("daevai.log"), help="Path to main.py's redirected log output")
    parser.add_argument("--out", type=Path, default=Path("monitor_report.csv"), help="CSV file to write/append rows to")
    parser.add_argument("--interval", type=float, default=300, help="Seconds between samples (default: 300 = 5 minutes)")
    parser.add_argument("--pid", type=int, default=None, help="Explicit PID to monitor for memory, if auto-detection is ambiguous")
    args = parser.parse_args()

    proc = psutil.Process(args.pid) if args.pid else _find_main_py_process()
    if proc is None:
        print("Proceeding without memory sampling (no main.py process found).")
    else:
        print(f"Monitoring memory for PID {proc.pid}.")
        proc.cpu_percent(interval=None)  # prime the internal counter; first real read is meaningless otherwise

    write_header = not args.out.exists()
    csv_file = args.out.open("a", newline="", encoding="utf-8")
    writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
    if write_header:
        writer.writeheader()
        csv_file.flush()

    counts = _IntervalCounts()
    log_position = 0
    if args.log.exists():
        # Start from the end of any pre-existing content -- this run's
        # counts should reflect what happens from now on, not history
        # from a previous run that happens to share the same log file.
        log_position = args.log.stat().st_size

    start_time = time.monotonic()
    print(f"Watching {args.log} -> writing rows to {args.out} every {args.interval:.0f}s. Ctrl+C to stop.")

    try:
        while True:
            time.sleep(args.interval)

            new_lines, log_position = _tail_new_lines(args.log, log_position)
            for line in new_lines:
                _process_log_line(line, counts)

            memory_mb, cpu_pct = _sample_memory_cpu(proc)
            elapsed_minutes = round((time.monotonic() - start_time) / 60, 1)
            status = _status_for_row(counts)

            row = {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "elapsed_minutes": elapsed_minutes,
                "memory_mb": memory_mb if memory_mb is not None else "",
                "cpu_percent": cpu_pct if cpu_pct is not None else "",
                "ws_connected": counts.ws_connected,
                "ws_disconnected": counts.ws_disconnected,
                "circuit_opened": counts.circuit_opened,
                "circuit_closed": counts.circuit_closed,
                "scheduler_job_error": counts.scheduler_job_error,
                "rate_limited": counts.rate_limited,
                "tracebacks": counts.tracebacks,
                "health_check_count": counts.health_check_count,
                "health_check_healthy_count": counts.health_check_healthy_count,
                "status": status,
            }
            writer.writerow(row)
            csv_file.flush()

            print(
                f"[{row['timestamp']}] t+{elapsed_minutes}m  "
                f"mem={row['memory_mb']}MB  "
                f"ws(+{counts.ws_connected}/-{counts.ws_disconnected})  "
                f"circuit(open={counts.circuit_opened},close={counts.circuit_closed})  "
                f"job_err={counts.scheduler_job_error}  "
                f"rate_limited={counts.rate_limited}  "
                f"tracebacks={counts.tracebacks}  "
                f"-- {status}"
            )

            counts.reset()

    except KeyboardInterrupt:
        print("\nStopped. Report so far is in", args.out)
    finally:
        csv_file.close()


if __name__ == "__main__":
    main()