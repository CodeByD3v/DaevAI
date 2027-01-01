"""Resource checks for the isolated research worker and its supervisor."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from collections.abc import Callable
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import psutil  # type: ignore[import-untyped]

from research.contracts import ResearchError
from research.windows_job import WindowsJob

REPLAY_SECONDS = 180
REPLAY_RSS = 2 << 30
INFERENCE_SECONDS = 60
INFERENCE_RSS = 512 << 20
OFFICIAL_ELAPSED_MS = 14_400_000
OFFICIAL_WORKING_SET_BYTES = 128 << 20
OFFICIAL_PRIVATE_COMMIT_BYTES = 512 << 20
OFFICIAL_REGISTRY_BYTES = 3 << 30
OFFICIAL_TRANSIENT_BYTES = 512 << 20


@dataclass(frozen=True, slots=True)
class OfficialHostQualification:
    execution_identity: str
    supervisor_sha256: str
    working_set_bytes: int
    private_commit_bytes: int
    registry_bytes: int
    transient_bytes: int
    elapsed_ms: int


def require_official_host(_registry_path: Path) -> OfficialHostQualification:
    """The engineering monitor cannot attest an official hard host envelope."""
    raise ResearchError("control_supervisor_unqualified")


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
    peak_registry_bytes: int = 0
    peak_journal_bytes: int = 0
    peak_scratch_bytes: int = 0
    peak_tree_commit_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class WorkerStorage:
    registry: Path
    scratch: Path
    registry_limit: int
    journal_limit: int
    scratch_limit: int

    def sizes(self) -> tuple[int, int, int]:
        def length(path: Path) -> int:
            try:
                info = path.lstat()
            except FileNotFoundError:
                return 0
            if (not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ResearchError("scratch_storage_limit")
            return info.st_size

        durable = length(self.registry)
        journal = sum(length(self.registry.with_name(self.registry.name + suffix))
                      for suffix in ("-journal", "-wal", "-shm"))
        scratch = 0
        for count, path in enumerate(self.scratch.rglob("*"), 1):
            if count > 4096:
                raise ResearchError("scratch_storage_limit")
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ResearchError("scratch_storage_limit")
            if stat.S_ISREG(info.st_mode):
                scratch += info.st_size
            if scratch > self.scratch_limit:
                break
        return durable, journal, scratch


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
    storage: WorkerStorage | None = None,
    kernel_tree_limit: bool = False,
) -> WorkerMetrics:
    """Run a pinned module in a new process without operational credentials."""
    permitted = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "SYSTEMDRIVE", "COMSPEC",
                 "USERPROFILE", "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in permitted}
    if kernel_tree_limit:
        # The single-worker pilot needs no BLAS thread pool. Its startup private
        # commit can otherwise exceed the whole job budget before replay starts.
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if storage is not None:
        env.update(TEMP=str(storage.scratch), TMP=str(storage.scratch), TMPDIR=str(storage.scratch))
    started = monotonic()
    state = "completed"
    peak = 0
    commit = None
    peaks = (0, 0, 0)

    def storage_reason() -> str | None:
        nonlocal peaks
        if storage is None:
            return None
        try:
            sizes = storage.sizes()
        except ResearchError as error:
            return error.reason
        peaks = max(peaks[0], sizes[0]), max(peaks[1], sizes[1]), max(peaks[2], sizes[2])
        for size, limit, reason in zip(
            sizes, (storage.registry_limit, storage.journal_limit, storage.scratch_limit),
            ("registry_storage_limit", "journal_storage_limit", "scratch_storage_limit"), strict=True,
        ):
            if size > limit:
                return reason
        return None

    def output_bytes() -> int:
        return stdout.stat().st_size + stderr.stat().st_size

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if kernel_tree_limit and sys.platform != "win32":
        raise ResearchError("worker_job_unavailable")
    if kernel_tree_limit:
        flags |= 0x00000004  # CREATE_SUSPENDED
    job_context = WindowsJob(rss) if kernel_tree_limit else nullcontext()
    with job_context as job, stdout.open("xb") as output, stderr.open("xb") as errors, subprocess.Popen(
        [sys.executable, "-B", "-m", module, *arguments], cwd=directory, env=env,
        stdout=output, stderr=errors, stdin=subprocess.DEVNULL,
        creationflags=flags,
    ) as child:
        observed = psutil.Process(child.pid)
        try:
            if job is not None:
                job.attach(child.pid)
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
                failure = storage_reason()
                if failure is not None or output_limit is not None and output_bytes() > output_limit:
                    state = failure or "artifact_limit"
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
            if job is not None:
                commit = job.peak()
        except BaseException:
            _stop_worker(child, observed)
            raise
    elapsed = monotonic() - started
    retained = output_bytes()
    if state == "completed":
        failure = storage_reason()
        if failure is not None:
            state = failure
        elif output_limit is not None and retained > output_limit:
            state = "artifact_limit"
        elif elapsed > seconds:
            state = "timeout"
        elif status:
            state = "error"
    return WorkerMetrics(state, elapsed, peak, status, retained, *peaks, commit)
