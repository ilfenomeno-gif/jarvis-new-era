"""Shared child-process lifecycle helpers (Windows Job Object kill-on-close)."""
from __future__ import annotations

import os
import threading
from typing import Any

_JOB_LOCK = threading.Lock()
_JOB_HANDLE: int | None = None
_KERNEL32: Any = None

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001


def _ensure_windows_job() -> tuple[Any, Any] | None:
    """Lazily create and configure a process-wide Windows kill-on-close Job Object."""
    global _JOB_HANDLE, _KERNEL32
    if os.name != "nt":
        return None
    with _JOB_LOCK:
        if _JOB_HANDLE is not None and _KERNEL32 is not None:
            return _KERNEL32, _JOB_HANDLE

        import ctypes
        from ctypes import wintypes

        class _IoCounters(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class _BasicLimitInformation(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimitInformation(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimitInformation),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL

        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return None

        limits = _ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            kernel.CloseHandle(job)
            return None

        _JOB_HANDLE = job
        _KERNEL32 = kernel
        return _KERNEL32, _JOB_HANDLE


def attach_kill_on_close_job(process: Any) -> bool:
    """Bind a child process to JARVIS's Windows kill-on-close Job Object.

    Returns True when the process is successfully assigned, False on non-Windows
    platforms or when attachment cannot be performed (fail-safe; never raises).
    """
    if os.name != "nt" or process is None:
        return False

    try:
        job_pair = _ensure_windows_job()
        if job_pair is None:
            return False
        kernel, job_handle = job_pair

        from ctypes import wintypes

        raw_handle = getattr(process, "_handle", None)
        opened_handle = None
        if raw_handle:
            proc_handle = wintypes.HANDLE(int(raw_handle))
        else:
            pid = getattr(process, "pid", None)
            if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
                return False
            opened_handle = kernel.OpenProcess(
                _PROCESS_SET_QUOTA | _PROCESS_TERMINATE,
                False,
                pid,
            )
            if not opened_handle:
                return False
            proc_handle = opened_handle

        try:
            return bool(kernel.AssignProcessToJobObject(job_handle, proc_handle))
        finally:
            if opened_handle:
                kernel.CloseHandle(opened_handle)
    except Exception:
        return False
