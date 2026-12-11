"""Opt-in subprocess sandbox for plugins.

Runs a plugin's ``run()`` in a separate Python subprocess speaking JSON over
stdin/stdout, with:
  * minimal scrubbed environment (no secrets leaked from parent ``os.environ``)
  * ``PYTHONPATH`` pointing to the project root so ``core.*`` / ``plugins.*`` work
  * bounded chunked stdout/stderr readers (preventing unbounded RAM allocation)
  * Windows Job Object (``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``) so child trees die
    deterministically on timeout or exit.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

DEFAULT_TIMEOUT_SEC = 30.0
# Model-written plugins get a much shorter leash: the watchdog kills the worker process after this many seconds.
AUTO_GENERATED_TIMEOUT_SEC = 10.0
MAX_OUTPUT_CHARS = 4000
_MAX_LINE_BYTES = 1_000_000
_MAX_STDERR_BYTES = 64_000
_READ_CHUNK_BYTES = 8192

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_WORKER = Path(__file__).with_name("_plugin_sandbox_worker.py")
_log = logging.getLogger(__name__)

_ALLOWED_ENV_KEYS = (
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "TEMP",
    "TMP",
    "PATHEXT",
    "WINDIR",
    "USERPROFILE",
    "HOME",
    "LANG",
    "LC_ALL",
)


class SandboxError(RuntimeError):
    pass


class SandboxTimeout(SandboxError):
    """The worker process exceeded its time budget and was killed."""


def _worker_python() -> str:
    """Interpreter for sandbox workers; a frozen exe is not one (it would relaunch Jarvis)."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    found = os.environ.get("JARVIS_SANDBOX_PYTHON") or shutil.which("python")
    if not found:
        raise SandboxError("sandboxed plugins need Python on PATH (or JARVIS_SANDBOX_PYTHON) in the .exe build")
    return found


def _build_sandbox_env(project_root: Path = _PROJECT_ROOT) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in _ALLOWED_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["PYTHONPATH"] = str(project_root)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _attach_win32_kill_on_close_job(proc: subprocess.Popen) -> int | None:
    """Bind child process to a Windows Job Object that kills the tree on close."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.windll.kernel32
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        # KILL_ON_JOB_CLOSE (0x2000) | ACTIVE_PROCESS (0x0008) | JOB_MEMORY (0x0200)
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x0008 | 0x0200
        info.BasicLimitInformation.ActiveProcessLimit = 4
        info.JobMemoryLimit = 512 * 1024 * 1024
        ok = kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info),
        )
        if not ok:
            # Fallback for restricted nested job environments: keep kill-on-close mandatory
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = 0x2000
            ok = kernel32.SetInformationJobObject(
                job, 9, ctypes.byref(info), ctypes.sizeof(info),
            )
        if not ok:
            kernel32.CloseHandle(job)
            return None
        if not kernel32.AssignProcessToJobObject(job, int(proc._handle)):
            kernel32.CloseHandle(job)
            return None
        return int(job)
    except Exception as exc:
        _log.warning("Win32 Job Object assignment failed (%s)", type(exc).__name__)
        return None


def _close_win32_job(job_handle: int | None) -> None:
    if job_handle is not None and sys.platform == "win32":
        with suppress(Exception):
            import ctypes
            ctypes.windll.kernel32.CloseHandle(job_handle)


def _read_bounded(stream, max_bytes: int, dest: dict, *, drain_excess: bool = False) -> None:
    chunks: list[bytes] = []
    total = 0
    overflow = False
    try:
        while True:
            chunk = stream.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            if overflow:
                continue
            total += len(chunk)
            if total > max_bytes:
                overflow = True
                keep = max(0, max_bytes - (total - len(chunk)))
                if keep:
                    chunks.append(chunk[:keep])
                if not drain_excess:
                    break
            else:
                chunks.append(chunk)
    except Exception:
        pass
    finally:
        with suppress(Exception):
            stream.close()
    dest["data"] = b"".join(chunks).decode("utf-8", errors="replace")
    dest["overflow"] = overflow


def run_sandboxed(
    plugin_file: str | Path,
    parameters: dict,
    *,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    python: str | None = None,
    restricted: bool = False,
    allowed_hosts: list | None = None,
) -> str:
    """Run a plugin's run(parameters) in a subprocess; return its spoken result.

    ``restricted`` arms the runtime guard (no writes, reads only under the Python/plugin roots, public network only);
    it is meant for auto-generated plugins. ``allowed_hosts`` (restricted only) narrows the network: None = any public
    host, ``[]`` = none, otherwise the listed names. Raises SandboxError on timeout, bad IPC, or a non-"ok" envelope.
    Never imports the plugin in this process.
    """
    plugin_file = Path(plugin_file)
    if not plugin_file.is_file():
        raise SandboxError(f"plugin file not found: {plugin_file}")
    if not _WORKER.is_file():
        raise SandboxError(f"sandbox worker missing: {_WORKER}")

    request = json.dumps({
        "plugin_file": str(plugin_file),
        "project_root": str(_PROJECT_ROOT),
        "parameters": parameters or {},
        "player_available": False,
        "restricted": bool(restricted),
        "allowed_hosts": list(allowed_hosts) if allowed_hosts is not None else None,
    }).encode("utf-8")

    from core.guardrails import trusted_internal_subprocess

    with trusted_internal_subprocess():
        proc = subprocess.Popen(
            [python or _worker_python(), str(_WORKER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_build_sandbox_env(),
            cwd=str(_PROJECT_ROOT),
        )
    job_handle = _attach_win32_kill_on_close_job(proc)
    stdout_box: dict = {"data": "", "overflow": False}
    stderr_box: dict = {"data": "", "overflow": False}
    t_out = threading.Thread(
        target=_read_bounded, args=(proc.stdout, _MAX_LINE_BYTES, stdout_box), daemon=True,
    )
    t_err = threading.Thread(
        target=_read_bounded, args=(proc.stderr, _MAX_STDERR_BYTES, stderr_box), daemon=True,
    )
    t_out.start()
    t_err.start()

    try:
        if proc.stdin is not None:
            try:
                proc.stdin.write(request)
                proc.stdin.flush()
            except BrokenPipeError:
                pass
            finally:
                with suppress(Exception):
                    proc.stdin.close()

        deadline = time.monotonic() + max(0.1, float(timeout))
        while proc.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                with suppress(Exception):
                    proc.wait(timeout=2.0)
                raise SandboxTimeout(f"plugin timed out after {timeout:.0f}s")
            if stdout_box.get("overflow"):
                proc.kill()
                with suppress(Exception):
                    proc.wait(timeout=2.0)
                raise SandboxError("IPC response too large")
            time.sleep(min(0.05, remaining))

        t_out.join(timeout=max(0.1, min(2.0, deadline - time.monotonic())))
        t_err.join(timeout=max(0.1, min(2.0, deadline - time.monotonic())))
        if stdout_box.get("overflow"):
            raise SandboxError("IPC response too large")
    finally:
        if proc.poll() is None:
            with suppress(Exception):
                proc.kill()
                proc.wait(timeout=1.0)
        _close_win32_job(job_handle)

    out = stdout_box["data"]
    err = stderr_box["data"]
    line = ""
    for candidate in out.splitlines():
        if candidate.strip():
            line = candidate
    if not line:
        raise SandboxError(
            f"no IPC response (exit {proc.returncode}): {err.strip()[:200]}"
        )
    if len(line.encode("utf-8", "replace")) > _MAX_LINE_BYTES:
        raise SandboxError("IPC response too large")

    try:
        envelope = json.loads(line)
    except json.JSONDecodeError:
        raise SandboxError("malformed IPC response") from None
    if not isinstance(envelope, dict):
        raise SandboxError("IPC response is not an object")

    if not envelope.get("ok"):
        raise SandboxError(str(envelope.get("error") or "unknown sandbox error"))

    result = envelope.get("result")
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return text[:MAX_OUTPUT_CHARS]
