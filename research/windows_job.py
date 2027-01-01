"""Kernel-enforced committed-memory bound for a disposable Windows worker tree."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Self

import psutil  # type: ignore[import-untyped]

from research.contracts import ResearchError


class _BasicLimit(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("minimum_working_set", ctypes.c_size_t),
                ("maximum_working_set", ctypes.c_size_t), ("processes", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]


class _JobLimit(ctypes.Structure):
    _fields_ = [("basic", _BasicLimit), ("io", ctypes.c_ulonglong * 6),
                ("process_limit", ctypes.c_size_t), ("job_limit", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class WindowsJob:
    """Assign before the first thread runs, and kill descendants on close."""

    def __init__(self, maximum_bytes: int, *, single_process_working_set: int | None = None) -> None:
        if sys.platform != "win32":
            raise ResearchError("worker_job_unavailable")
        self.limit = maximum_bytes
        self.working_set = single_process_working_set
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        k = self.kernel
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.c_void_p]
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenThread.restype = wintypes.HANDLE
        k.ResumeThread.argtypes = [wintypes.HANDLE]
        k.ResumeThread.restype = wintypes.DWORD
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.SetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
        k.GetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                                ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(wintypes.DWORD)]

    def __enter__(self) -> Self:
        self.handle = self.kernel.CreateJobObjectW(None, None)
        bounds = _JobLimit()
        bounds.basic.flags = 0x0200 | 0x2000  # JOB_MEMORY | KILL_ON_JOB_CLOSE
        bounds.job_limit = self.limit
        if self.working_set is not None:
            bounds.basic.flags |= 0x0008  # ACTIVE_PROCESS
            bounds.basic.processes = 1
        if not self.handle:
            raise ResearchError("worker_job_unavailable")
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(bounds), ctypes.sizeof(bounds)):
            self.kernel.CloseHandle(self.handle)
            raise ResearchError("worker_job_unavailable")
        return self

    def attach(self, pid: int) -> None:
        rights = 0x0100 | 0x0001  # SET_QUOTA | TERMINATE
        if self.working_set is not None:
            rights |= 0x1000  # QUERY_LIMITED_INFORMATION
        process = self.kernel.OpenProcess(rights, False, pid)
        if not process:
            raise ResearchError("worker_job_unavailable")
        try:
            if not self.kernel.AssignProcessToJobObject(self.handle, process):
                raise ResearchError("worker_job_unavailable")
            if self.working_set is not None:
                self._apply_hard_working_set(process, self.working_set)
            threads = psutil.Process(pid).threads()
            if len(threads) != 1:
                raise ResearchError("worker_job_unavailable")
            thread = self.kernel.OpenThread(0x0002, False, threads[0].id)
            if not thread:
                raise ResearchError("worker_job_unavailable")
            try:
                if self.kernel.ResumeThread(thread) != 1:
                    raise ResearchError("worker_job_unavailable")
            finally:
                self.kernel.CloseHandle(thread)
        finally:
            self.kernel.CloseHandle(process)

    def _apply_hard_working_set(self, process: int, maximum: int) -> None:
        minimum = 1 << 20
        if maximum < minimum or not self.kernel.SetProcessWorkingSetSizeEx(process, minimum, maximum, 4):
            raise ResearchError("worker_working_set_unavailable")
        current_minimum, current_maximum, flags = ctypes.c_size_t(), ctypes.c_size_t(), wintypes.DWORD()
        if (not self.kernel.GetProcessWorkingSetSizeEx(process, ctypes.byref(current_minimum),
                                                      ctypes.byref(current_maximum), ctypes.byref(flags))
                or current_maximum.value != maximum or flags.value & 0xC != 4):
            raise ResearchError("worker_working_set_unavailable")

    def peak(self) -> int:
        bounds = _JobLimit()
        if not self.kernel.QueryInformationJobObject(self.handle, 9, ctypes.byref(bounds), ctypes.sizeof(bounds), None):
            raise ResearchError("worker_job_unavailable")
        return int(bounds.peak_job)

    def __exit__(self, *_args: object) -> None:
        self.kernel.CloseHandle(self.handle)
