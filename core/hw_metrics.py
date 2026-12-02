"""Unified hardware metrics readers and background sampling service."""

from __future__ import annotations

import ctypes
import platform
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

import psutil

from core.gpu_metrics import read_nvidia_gpu_metrics


@dataclass(frozen=True)
class HardwareSnapshot:
    cpu: float = 0.0
    mem: float = 0.0
    net: float = 0.0
    gpu: float = -1.0
    tmp: float = -1.0

    def as_dict(self) -> dict[str, float]:
        return {
            "cpu": self.cpu,
            "mem": self.mem,
            "net": self.net,
            "gpu": self.gpu,
            "tmp": self.tmp,
        }


class _NvmlUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


_PYNVML_IMPORT_FAILED = False
_WMI_TEMP_FAILED = False


def read_gpu_utilization_percent(
    *,
    os_name: str | None = None,
    unix_lib_cache: list[object | None] | None = None,
) -> float:
    """Return GPU utilization % (0..100) or -1.0 when unavailable."""
    global _PYNVML_IMPORT_FAILED
    system = os_name or platform.system()
    if system == "Windows":
        metrics = read_nvidia_gpu_metrics()
        if metrics.utilization is not None:
            return float(metrics.utilization)
    if not _PYNVML_IMPORT_FAILED:
        try:
            import pynvml  # type: ignore

            pynvml.nvmlInit()
            try:
                handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                return float(pynvml.nvmlDeviceGetUtilizationRates(handle).gpu)
            finally:
                with suppress(Exception):
                    pynvml.nvmlShutdown()
        except ImportError:
            _PYNVML_IMPORT_FAILED = True
        except Exception:
            pass

    if system in ("Linux", "Darwin"):
        lib_name = "libnvidia-ml.so.1" if system == "Linux" else "libnvidia-ml.dylib"
        try:
            lib = unix_lib_cache[0] if unix_lib_cache else None
            if lib is None:
                lib = ctypes.CDLL(lib_name)
                lib.nvmlInit_v2()
                if unix_lib_cache is not None:
                    unix_lib_cache[0] = lib
            device = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(device)) != 0:
                return -1.0
            util = _NvmlUtilization()
            if lib.nvmlDeviceGetUtilizationRates(device, ctypes.byref(util)) != 0:
                return -1.0
            return float(util.gpu)
        except Exception:
            return -1.0
    return -1.0


def read_gpu_vram_stats(
    *,
    valid_percent: Callable[[object], float | None],
    valid_number: Callable[[object], float | None],
) -> dict[str, float | None]:
    """Return GPU utilization and VRAM counters via pynvml or GPUtil fallback."""
    result: dict[str, float | None] = {
        "gpu_percent": None,
        "gpu_memory_percent": None,
        "gpu_memory_used_bytes": None,
        "gpu_memory_total_bytes": None,
    }
    try:
        import pynvml

        initialized = False
        try:
            pynvml.nvmlInit()
            initialized = True
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            result["gpu_percent"] = valid_percent(utilization.gpu)
            used = valid_number(memory.used)
            total = valid_number(memory.total)
            result["gpu_memory_used_bytes"] = int(used) if used is not None else None
            result["gpu_memory_total_bytes"] = int(total) if total is not None else None
            if used is not None and total:
                result["gpu_memory_percent"] = min(used / total * 100.0, 100.0)
        finally:
            if initialized:
                with suppress(Exception):
                    pynvml.nvmlShutdown()
        return result
    except Exception:
        pass

    with suppress(Exception):
        import GPUtil

        devices = GPUtil.getGPUs()
        if devices:
            device = devices[0]
            result["gpu_percent"] = valid_percent(device.load * 100.0)
            used = valid_number(device.memoryUsed * 1024**2)
            total = valid_number(device.memoryTotal * 1024**2)
            result["gpu_memory_used_bytes"] = int(used) if used is not None else None
            result["gpu_memory_total_bytes"] = int(total) if total is not None else None
            if used is not None and total:
                result["gpu_memory_percent"] = min(used / total * 100.0, 100.0)
    return result


def read_max_temperature_celsius(psutil_mod=psutil) -> float | None:
    """Return maximum reported sensor temperature in Celsius or None."""
    temperatures = getattr(psutil_mod, "sensors_temperatures", None)
    if temperatures is None:
        return None
    try:
        readings = temperatures()
        values = [
            float(entry.current)
            for entries in readings.values()
            for entry in entries
            if entry.current is not None
        ]
        return max(values) if values else None
    except Exception:
        return None


def read_temperature_celsius(*, os_name: str | None = None) -> float:
    """Return representative CPU/system temperature in Celsius or -1.0 when N/A."""
    system = os_name or platform.system()
    try:
        temps = psutil.sensors_temperatures()
        for name in (
            "coretemp",
            "k10temp",
            "cpu_thermal",
            "acpitz",
            "cpu-thermal",
            "zenpower",
            "it8688",
        ):
            if name in temps and temps[name]:
                return float(temps[name][0].current)
        for entries in temps.values():
            if entries:
                return float(entries[0].current)
    except Exception:
        pass

    global _WMI_TEMP_FAILED
    if system == "Windows" and not _WMI_TEMP_FAILED:
        try:
            import wmi  # type: ignore

            client = wmi.WMI(namespace="root/wmi")
            zones = client.MSAcpi_ThermalZoneTemperature()
            if zones:
                return float(zones[0].CurrentTemperature / 10.0) - 273.15
        except Exception:
            _WMI_TEMP_FAILED = True
    return -1.0


class HardwareMetricsService:
    """Background hardware telemetry sampler (CPU, RAM, net MB/s, GPU, temp)."""

    def __init__(self, *, interval_seconds: float = 1.5, os_name: str | None = None) -> None:
        self.cpu = 0.0
        self.mem = 0.0
        self.net = 0.0
        self.gpu = -1.0
        self.tmp = -1.0
        self._os_name = os_name or platform.system()
        self._interval = interval_seconds
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        self._pynvml = None
        self._nv_handle = None
        self._unix_nv_lib: list[object | None] = [None]
        self._unix_nv_failed = False
        self._win_gpu_failed = False
        self._wmi_temp_failed = False
        with suppress(Exception):
            import pynvml  # type: ignore

            pynvml.nvmlInit()
            self._nv_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            self._pynvml = pynvml
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while self._running:
            with suppress(Exception):
                self._update()
            time.sleep(self._interval)

    def close(self) -> None:
        """Stop the sampling thread and release NVML (idempotent)."""
        self._running = False
        thread = getattr(self, "_thread", None)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        if self._pynvml is not None:
            with suppress(Exception):
                self._pynvml.nvmlShutdown()
            self._pynvml = None
            self._nv_handle = None

    def __del__(self) -> None:
        with suppress(Exception):
            self.close()

    def _update(self) -> None:
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent
        counters = psutil.net_io_counters()
        now = time.time()
        dt = now - self._last_net_t
        if dt > 0:
            sent = (counters.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (counters.bytes_recv - self._last_net.bytes_recv) / dt
            net = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net = counters
        self._last_net_t = now
        gpu = self._get_gpu()
        tmp = self._get_temp()
        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp

    def _get_gpu(self) -> float:
        if self._pynvml is not None and self._nv_handle is not None:
            with suppress(Exception):
                return float(self._pynvml.nvmlDeviceGetUtilizationRates(self._nv_handle).gpu)
        if self._os_name == "Windows":
            if self._win_gpu_failed:
                return -1.0
            metrics = read_nvidia_gpu_metrics()
            if metrics.utilization is not None:
                return float(metrics.utilization)
            self._win_gpu_failed = True
            return -1.0
        if self._unix_nv_failed:
            return -1.0
        value = read_gpu_utilization_percent(
            os_name=self._os_name,
            unix_lib_cache=self._unix_nv_lib,
        )
        if value < 0 and self._unix_nv_lib[0] is None:
            self._unix_nv_failed = True
        return value

    def _get_temp(self) -> float:
        if self._wmi_temp_failed:
            return -1.0
        value = read_temperature_celsius(os_name=self._os_name)
        if value < 0 and _WMI_TEMP_FAILED:
            self._wmi_temp_failed = True
        return value

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            return HardwareSnapshot(
                cpu=self.cpu,
                mem=self.mem,
                net=self.net,
                gpu=self.gpu,
                tmp=self.tmp,
            ).as_dict()
