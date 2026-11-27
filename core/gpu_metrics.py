"""In-process GPU metrics helpers using NVML DLL via ctypes (zero subprocesses)."""

from __future__ import annotations

import atexit
import ctypes
import os
import threading
from contextlib import suppress
from dataclasses import dataclass

_NVML_TEMPERATURE_GPU = 0
_LOCK = threading.Lock()
_NVML_LIB: object = None
_NVML_OK: bool | None = None
_SHUTDOWN_REGISTERED = False


@dataclass(frozen=True)
class GpuMetrics:
    utilization: float | None = None
    temperature: float | None = None
    name: str = ""


class _NvmlUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _shutdown_nvml() -> None:
    global _NVML_LIB
    lib = _NVML_LIB
    if lib is not None:
        with suppress(Exception):
            lib.nvmlShutdown()
        _NVML_LIB = None


def _ensure_nvml():
    global _NVML_LIB, _NVML_OK, _SHUTDOWN_REGISTERED
    if _NVML_OK is False:
        return None
    if _NVML_LIB is not None:
        return _NVML_LIB
    if os.name != "nt":
        _NVML_OK = False
        return None

    for dll_name in ("nvml", r"C:\Windows\System32\nvml.dll"):
        try:
            lib = ctypes.WinDLL(dll_name)
            rc = lib.nvmlInit_v2()
            if rc != 0:
                continue
            _NVML_LIB = lib
            _NVML_OK = True
            if not _SHUTDOWN_REGISTERED:
                atexit.register(_shutdown_nvml)
                _SHUTDOWN_REGISTERED = True
            return _NVML_LIB
        except Exception:
            continue

    _NVML_OK = False
    return None


def read_nvidia_gpu_metrics() -> GpuMetrics:
    """Return NVIDIA GPU utilization %, temperature C, and name without spawning processes."""
    with _LOCK:
        lib = _ensure_nvml()
        if lib is None:
            return GpuMetrics()
        try:
            device = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(device)) != 0:
                return GpuMetrics()

            util = _NvmlUtilization()
            if lib.nvmlDeviceGetUtilizationRates(device, ctypes.byref(util)) != 0:
                return GpuMetrics()

            temp_c: float | None = None
            temp_val = ctypes.c_uint()
            with suppress(Exception):
                if lib.nvmlDeviceGetTemperature(
                    device, _NVML_TEMPERATURE_GPU, ctypes.byref(temp_val)
                ) == 0:
                    temp_c = float(temp_val.value)

            gpu_name = ""
            with suppress(Exception):
                buf = ctypes.create_string_buffer(96)
                if lib.nvmlDeviceGetName(device, buf, len(buf)) == 0:
                    gpu_name = buf.value.decode("utf-8", errors="replace").strip()

            return GpuMetrics(
                utilization=float(util.gpu),
                temperature=temp_c,
                name=gpu_name,
            )
        except Exception:
            return GpuMetrics()
