"""Worker-supervisor tests use only synthetic benchmark entry points."""

import subprocess
import sys
from pathlib import Path
from time import sleep

import pytest

from research.contracts import ResearchError
from research.limits import (
    REPLAY_RSS,
    WorkerStorage,
    measure_module,
    require_official_host,
)
from research.windows_job import WindowsJob


def test_supervisor_distinguishes_deadline_and_memory_failures(tmp_path: Path) -> None:
    cases = (("timeout", .01, REPLAY_RSS), ("rss_limit", 15, 1))
    for reason, seconds, rss in cases:
        result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=seconds, rss=rss,
                                directory=Path.cwd(), stdout=tmp_path / f"{reason}.out",
                                stderr=tmp_path / f"{reason}.err")
        assert result.state == reason
        assert result.exit_code != 0


def test_supervisor_counts_python_worker_memory(tmp_path: Path) -> None:
    result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=15, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err")
    assert result.state == "completed"
    # The Windows virtual environment launcher alone uses much less than this.
    assert result.peak_rss_bytes > 16 << 20


def test_supervisor_checks_output_cap_even_on_rapid_final_exit(tmp_path: Path) -> None:
    result = measure_module("tools.benchmark_p1d", ("--worker", "overflow"), seconds=15, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err", output_limit=1)
    assert result.state == "artifact_limit"
    assert result.output_bytes > 1


@pytest.mark.parametrize(("surface", "reason"), (
    ("ledger.sqlite", "registry_storage_limit"),
    ("ledger.sqlite-journal", "journal_storage_limit"),
    ("scratch/pending", "scratch_storage_limit"),
))
def test_supervisor_stops_synthetic_storage_overflow(tmp_path: Path, surface: str, reason: str) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    storage = WorkerStorage(tmp_path / "ledger.sqlite", scratch, 32, 32, 32)
    result = measure_module("tests.test_p1d_limits", (str(tmp_path / surface),), seconds=10, rss=REPLAY_RSS,
                            directory=Path.cwd(), stdout=tmp_path / "out", stderr=tmp_path / "err",
                            storage=storage)
    assert result.state == reason and result.exit_code != 0
    assert max(result.peak_scratch_bytes, result.peak_registry_bytes, result.peak_journal_bytes) == 512


@pytest.mark.skipif(sys.platform != "win32", reason="native Windows working-set and Job limits")
def test_native_one_process_job_denies_descendants_and_samples_do_not_qualify(tmp_path: Path) -> None:
    marker = tmp_path / "unexpected-descendant"
    script = """
import ctypes
import subprocess
import sys

class Counters(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('faults', ctypes.c_ulong), ('sizes', ctypes.c_size_t * 8)]

kernel = ctypes.WinDLL('kernel32')
kernel.GetCurrentProcess.restype = ctypes.c_void_p
kernel.K32GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)
committed = bytearray(64 << 20)
for i in range(0, len(committed), 4096):
    committed[i] = 42
memory = Counters()
assert kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(memory), ctypes.sizeof(memory))
try:
    child = subprocess.run([sys.executable, '-B', '-c',
        'from pathlib import Path; import sys; Path(sys.argv[1]).touch()', sys.argv[1]],
        check=False, timeout=5)
    assert child.returncode != 0
except OSError:
    pass
print(memory.sizes[0], memory.sizes[1])
"""
    executable = getattr(sys, "_base_executable", sys.executable)
    with WindowsJob(128 << 20, single_process_working_set=32 << 20) as job, subprocess.Popen(
        [executable, "-B", "-I", "-c", script, str(marker)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000004,
    ) as worker:
        try:
            job.attach(worker.pid)
            output, errors = worker.communicate(timeout=15)
        finally:
            if worker.poll() is None:
                worker.kill()
        assert worker.returncode == 0, errors
        peak, current = map(int, output.split())
        assert peak >= current > 0
        print(f"Requested working set: {32 << 20}, peak: {peak}, current: {current}")
        assert job.peak() >= 64 << 20
    assert not marker.exists()
    with pytest.raises(ResearchError, match="control_supervisor_unqualified"):
        require_official_host(tmp_path / "scratch-registry.sqlite")


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(b"x" * 512)
    sleep(5)
