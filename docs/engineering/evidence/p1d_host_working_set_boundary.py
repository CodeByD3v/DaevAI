"""Probe native Windows working-set ceilings with no datasets or seed calls."""

from __future__ import annotations

import json
import subprocess
import sys

from research.windows_job import WindowsJob

WORKER = """
import ctypes
import json

class Counters(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('faults', ctypes.c_ulong), ('sizes', ctypes.c_size_t * 8)]

api = ctypes.WinDLL('kernel32', use_last_error=True)
api.GetCurrentProcess.restype = ctypes.c_void_p
api.K32GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)
samples = []

def query():
    counters = Counters()
    assert api.K32GetProcessMemoryInfo(api.GetCurrentProcess(), ctypes.byref(counters), ctypes.sizeof(counters))
    samples.append((counters.sizes[0], counters.sizes[1]))

query()
blocks = []
for _ in range(12):
    block = bytearray(16 << 20)
    for page in range(0, len(block), 4096):
        block[page] = 0x5a
    blocks.append(block)
    query()
for stride in (1, 5, 11):
    for index in range(len(blocks)):
        block = blocks[index * stride % len(blocks)]
        for page in range(len(block) - 4096, -1, -4096):
            block[page] = 0xa5
        query()
print(json.dumps(samples))
"""


def run(cap: int) -> dict[str, object]:
    executable = getattr(sys, "_base_executable", sys.executable)
    with WindowsJob(512 << 20, single_process_working_set=cap) as job, subprocess.Popen(
        [executable, "-B", "-I", "-c", WORKER],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=0x00000004 | subprocess.CREATE_NO_WINDOW,
    ) as worker:
        try:
            job.attach(worker.pid)
            stdout, stderr = worker.communicate(timeout=20)
        finally:
            if worker.poll() is None:
                worker.kill()
        if worker.returncode != 0:
            raise RuntimeError(stderr.decode(errors="replace"))
        samples = json.loads(stdout)
        return {
            "cap_bytes": cap,
            "first_sample": samples[0],
            "max_peak": max(peak for peak, _ in samples),
            "max_current": max(current for _, current in samples),
            "sample_count": len(samples),
            "job_peak_commit": job.peak(),
        }


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Windows is required")
    for mib in (32, 128, 128, 128):
        print(json.dumps(run(mib << 20)), flush=True)
