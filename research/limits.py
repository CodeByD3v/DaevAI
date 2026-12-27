"""Resource checks for the isolated research worker and its supervisor."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import psutil  # type: ignore[import-untyped]

from research.contracts import ResearchError

REPLAY_SECONDS = 180
REPLAY_RSS = 2 << 30
INFERENCE_SECONDS = 60
INFERENCE_RSS = 512 << 20


class WorkerGuard:
    def __init__(self, seconds: float, rss: int, *, aggregate: Callable[[], None] | None = None) -> None:
        self._deadline = monotonic() + seconds
        self._process = psutil.Process()
        self._maximum_rss = rss
        self._aggregate = aggregate
        self.peak_rss = 0

    def check(self) -> None:
        if self._aggregate is not None:
            self._aggregate()
        memory = self._process.memory_info()
        self.peak_rss = max(self.peak_rss, getattr(memory, "peak_wset", memory.rss))
        if monotonic() > self._deadline:
            raise ResearchError("worker_timeout")
        if memory.rss > self._maximum_rss:
            raise ResearchError("worker_rss_limit")


@dataclass(frozen=True, slots=True)
class WorkerMetrics:
    state: str
    elapsed_seconds: float
    peak_rss_bytes: int
    exit_code: int
    output_bytes: int


def _stop_worker(child: subprocess.Popen[bytes], observed: psutil.Process) -> None:
    with suppress(psutil.NoSuchProcess):
        for process in reversed(observed.children(recursive=True)):
            with suppress(psutil.NoSuchProcess):
                process.kill()
    child.kill()
    child.wait()


def measure_module(
    module: str, arguments: tuple[str, ...], *, seconds: float, rss: int,
    directory: Path, stdout: Path, stderr: Path, output_limit: int | None = None,
) -> WorkerMetrics:
    """Run a pinned module in a new process without operational credentials."""
    permitted = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "SYSTEMDRIVE", "COMSPEC",
                 "USERPROFILE", "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in permitted}
    started = monotonic()
    state = "completed"
    peak = 0

    def output_bytes() -> int:
        return stdout.stat().st_size + stderr.stat().st_size

    with stdout.open("xb") as output, stderr.open("xb") as errors, subprocess.Popen(
        [sys.executable, "-B", "-m", module, *arguments], cwd=directory, env=env,
        stdout=output, stderr=errors, stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as child:
        observed = psutil.Process(child.pid)
        try:
            while child.poll() is None:
                try:
                    # On Windows a virtual environment launcher owns the subprocess
                    # handle, while the actual interpreter runs in its child.
                    sample = 0
                    for process in (observed, *observed.children(recursive=True)):
                        with suppress(psutil.NoSuchProcess):
                            info = process.memory_info()
                            sample += getattr(info, "peak_wset", info.rss)
                    peak = max(peak, sample)
                except psutil.NoSuchProcess:
                    break
                if output_limit is not None and output_bytes() > output_limit:
                    state = "artifact_limit"
                    _stop_worker(child, observed)
                    break
                if monotonic() - started > seconds or peak > rss:
                    state = "timeout" if peak <= rss else "rss_limit"
                    _stop_worker(child, observed)
                    break
                try:
                    child.wait(.025)
                except subprocess.TimeoutExpired:
                    pass
            status = child.wait()
        except BaseException:
            _stop_worker(child, observed)
            raise
    elapsed = monotonic() - started
    retained = output_bytes()
    if state == "completed":
        if output_limit is not None and retained > output_limit:
            state = "artifact_limit"
        elif elapsed > seconds:
            state = "timeout"
        elif status:
            state = "error"
    return WorkerMetrics(state, elapsed, peak, status, retained)
