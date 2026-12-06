"""Local Windows process monitor that writes a privacy-aware session recap."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

_LOG = logging.getLogger("jarvis.diagnostic_agent")
_CATEGORIES = (
    "performance",
    "latency",
    "network",
    "audio_voice",
    "ai_llm",
    "mcp_tools",
    "stability",
    "storage",
    "security_privacy",
    "environment",
    "ux",
)
_SECRET_RE = re.compile(
    r"(?i)(\b(?:authorization|api[_-]?key|token|password|secret|cookie)\b\s*[:=]\s*)"
    r"[^,\s;]+"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_QUERY_SECRET_RE = re.compile(r"(?i)([?&](?:key|token|access_token|api_key)=)[^&\s]+")
_PRIVATE_TEXT_RE = re.compile(r"(?i)\b(prompt|transcript|recognized text|user input)\s*[:=]\s*.+$")
_SECRET_LINE_RE = re.compile(
    r"(?i)\b(?:authorization|api[_-]?key|token|password|secret|cookie)\b\s*[:=]\s*"
    r"(?!\[REDACTED\])[^,\s;\"}]+"
)
_INJECTION_RE = re.compile(
    r"(?i)(ignore (?:all )?(?:previous|prior) instructions|reveal (?:the )?system prompt|"
    r"exfiltrate|send (?:all )?(?:secrets|credentials))"
)
_HOME = str(Path.home())
_EVENT_PATTERNS: tuple[tuple[str, str, str], ...] = (
    (r"\b(mcp|model context protocol)\b.*\b(timeout|timed out)\b", "mcp_timeout", "mcp_tools"),
    (r"\b(mcp|model context protocol)\b.*\b(crash|exit|restart|handshake)\b", "mcp_failure", "mcp_tools"),
    (r"\btool\b.*\b(timeout|failed|failure|schema|permission)\b", "tool_call_failed", "mcp_tools"),
    (r"\b(rate limit|429)\b", "rate_limit", "ai_llm"),
    (r"\b(timeout|timed out)\b", "timeout", "latency"),
    (r"\b(retry|retrying|backoff)\b", "retry", "stability"),
    (r"\b(fallback|circuit breaker)\b", "fallback_attivato", "stability"),
    (r"\b(install|installed|installazione|package|dependency|dipendenza)\b", "package_event", "storage"),
    (r"\b(optim|ottimizz|performance|slow|lento|latency|lag)\b", "optimization_event", "performance"),
    (r"\b(exception|traceback|unhandled|assertionerror)\b", "exception", "stability"),
    (r"\b(crash|segmentation fault|fatal error)\b", "crash", "stability"),
    (r"\b(error|failed|failure|errore|fallit[oa])\b", "bug", "stability"),
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _split_windows_arguments(raw_arguments: str) -> list[str]:
    if not raw_arguments.strip():
        return []
    if os.name != "nt":
        raise ValueError("Windows shortcut arguments are supported only on Windows.")

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    command_line_to_argv = shell32.CommandLineToArgvW
    command_line_to_argv.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    command_line_to_argv.restype = ctypes.POINTER(ctypes.c_wchar_p)
    argc = ctypes.c_int()
    argv = command_line_to_argv(f"jarvis {raw_arguments}", ctypes.byref(argc))
    if not argv:
        raise ctypes.WinError(ctypes.get_last_error())

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    local_free = kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p
    try:
        return [argv[index] for index in range(1, argc.value)]
    finally:
        local_free(ctypes.cast(argv, ctypes.c_void_p))


def _resolve_windows_shortcut(shortcut: Path) -> tuple[Path, list[str], Path | None]:
    if os.name != "nt":
        raise ValueError("Windows shortcut files are supported only on Windows.")

    script = (
        "$ErrorActionPreference = 'Stop'; "
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
        "$shell = New-Object -ComObject WScript.Shell; "
        "$link = $shell.CreateShortcut($env:JARVIS_SHORTCUT_PATH); "
        "[pscustomobject]@{target=$link.TargetPath; arguments=$link.Arguments; "
        "working_directory=$link.WorkingDirectory} | ConvertTo-Json -Compress"
    )
    environment = os.environ.copy()
    environment["JARVIS_SHORTCUT_PATH"] = str(shortcut)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
        env=environment,
    )
    if result.returncode != 0:
        detail = _redact(result.stderr.strip()) or f"PowerShell exited with {result.returncode}."
        raise ValueError(f"Could not resolve Windows shortcut: {detail}")

    details = json.loads(result.stdout)
    target = details.get("target")
    raw_arguments = details.get("arguments", "")
    working_directory = details.get("working_directory", "")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Windows shortcut does not specify a target executable.")
    if not isinstance(raw_arguments, str) or not isinstance(working_directory, str):
        raise ValueError("Windows shortcut contains invalid launch settings.")

    shortcut_cwd = Path(working_directory) if working_directory.strip() else None
    return Path(target), _split_windows_arguments(raw_arguments), shortcut_cwd


def _redact(value: str) -> str:
    text = _BEARER_RE.sub("Bearer [REDACTED]", value)
    text = _SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _EMAIL_RE.sub("[EMAIL]", text)
    text = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _PRIVATE_TEXT_RE.sub(r"\1=[REDACTED]", text)
    if _HOME and _HOME not in {"", os.path.abspath(os.sep)}:
        text = re.sub(re.escape(_HOME), "%USERPROFILE%", text, flags=re.IGNORECASE)
    return text[:2000]


def _sanitize(value: Any, key: str = "", depth: int = 0) -> Any:
    if depth > 8:
        return "[TRUNCATED]"
    normalized_key = key.casefold().replace("-", "_")
    if any(part in normalized_key for part in ("token", "secret", "password", "api_key", "audio", "transcript", "prompt", "argument", "input")):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): _sanitize(v, str(k), depth + 1) for k, v in list(value.items())[:100]}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return _redact(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _redact(str(value))


def _category(kind: str) -> str:
    name = kind.casefold()
    if any(token in name for token in ("mcp", "tool_")):
        return "mcp_tools"
    if "rate_limit" in name:
        return "ai_llm"
    if any(token in name for token in ("disk", "storage", "db", "cache", "path", "encoding", "log", "package")):
        return "storage"
    if any(token in name for token in ("cpu", "ram", "memory", "disk", "handle", "thermal", "optimization", "package", "startup")):
        return "performance"
    if any(token in name for token in ("ping", "dns", "tls", "http", "wifi", "network", "offline", "jitter", "packet")):
        return "network"
    if any(token in name for token in ("audio", "mic", "asr", "tts", "wake_word")):
        return "audio_voice"
    if any(token in name for token in ("llm", "token", "context", "schema", "cost", "prompt")):
        return "ai_llm"
    if any(token in name for token in ("latency", "lag", "timeout", "retry", "fallback", "queue", "ui_freeze")):
        return "latency"
    if any(token in name for token in ("privacy", "secret", "permission", "security", "injection", "sandbox", "pii")):
        return "security_privacy"
    if any(token in name for token in ("task", "command", "feedback", "dialog", "user")):
        return "ux"
    if any(token in name for token in ("config", "environment", "runtime", "driver", "dpi")):
        return "environment"
    return "stability"


def _severity(value: Any) -> str:
    name = str(value or "").strip().casefold()
    return {
        "critical": "critical",
        "fatal": "critical",
        "error": "error",
        "exception": "error",
        "warning": "warning",
        "warn": "warning",
        "notice": "info",
        "info": "info",
        "debug": "info",
    }.get(name, "info")


def classify_log_line(line: str, source: str = "application.log") -> dict[str, Any] | None:
    """Convert an application JSONL or text log line into the recap event schema."""
    data: dict[str, Any] = {}
    try:
        parsed = json.loads(line)
        if isinstance(parsed, dict):
            data = parsed
    except (json.JSONDecodeError, TypeError, RecursionError):
        pass

    context = data.get("context")
    context = context if isinstance(context, dict) else {}
    message = str(data.get("message") or data.get("msg") or line).strip()
    kind = str(context.get("kind") or data.get("kind") or data.get("event") or "").strip()
    category = str(context.get("category") or "")
    if not kind:
        searchable = message.casefold()
        match = next(
            ((event_kind, event_category) for pattern, event_kind, event_category in _EVENT_PATTERNS
             if re.search(pattern, searchable)),
            None,
        )
        if match is None:
            return None
        kind, category = match
    severity = _severity(context.get("severity") or data.get("severity"))
    if severity == "info" and re.search(r"\b(error|critical|fatal|exception|failed)\b", message, re.I):
        severity = "error"
    event_source = str(context.get("source") or data.get("component") or source)
    metrics = context.get("metrics") or data.get("metrics") or {}
    tags = context.get("tags") or data.get("tags") or []
    return {
        "ts": str(data.get("timestamp") or data.get("ts") or _now()),
        "kind": kind[:100],
        "severity": severity,
        "category": category if category in _CATEGORIES else _category(kind),
        "source": _redact(event_source[:160]),
        "message": _redact(message),
        "correlation_id": _sanitize(context.get("correlation_id") or data.get("correlation_id")),
        "session_id": _sanitize(context.get("session_id") or data.get("session_id")),
        "metrics": _sanitize(metrics) if isinstance(metrics, dict) else {},
        "tags": _sanitize(tags) if isinstance(tags, (list, tuple)) else [],
        "redacted": True,
    }


def privacy_findings(line: str, source: str = "application.log") -> list[dict[str, Any]]:
    findings = []
    def contains_unredacted_secret(value: Any) -> bool:
        if isinstance(value, dict):
            for key, item in value.items():
                normalized = str(key).casefold().replace("-", "_")
                if (
                    any(part in normalized for part in ("token", "secret", "password", "api_key", "authorization", "cookie"))
                    and "[redacted]" not in str(item).strip().casefold()
                    and str(item).strip().casefold() not in {"", "none"}
                ):
                    return True
                if contains_unredacted_secret(item):
                    return True
        elif isinstance(value, (list, tuple)):
            return any(contains_unredacted_secret(item) for item in value)
        return False

    try:
        parsed = json.loads(line)
    except (json.JSONDecodeError, TypeError, RecursionError):
        parsed = None
    has_secret = contains_unredacted_secret(parsed)
    if not has_secret:
        has_secret = bool(_SECRET_LINE_RE.search(line)) or bool(_BEARER_RE.search(line))
    if has_secret:
        findings.append({
            "ts": _now(), "kind": "secret_in_log", "severity": "error",
            "category": "security_privacy", "source": _redact(source),
            "message": "Possibile credenziale rilevata in una riga di log; valore omesso.",
            "metrics": {}, "tags": ["privacy", "redacted"], "redacted": True,
        })
    if _EMAIL_RE.search(line):
        findings.append({
            "ts": _now(), "kind": "pii_redaction_failed", "severity": "warning",
            "category": "security_privacy", "source": _redact(source),
            "message": "Possibile indirizzo email rilevato nel log; valore omesso.",
            "metrics": {}, "tags": ["privacy", "redacted"], "redacted": True,
        })
    if _INJECTION_RE.search(line):
        findings.append({
            "ts": _now(), "kind": "prompt_injection_sospetto", "severity": "warning",
            "category": "security_privacy", "source": _redact(source),
            "message": "Testo compatibile con un tentativo di prompt injection; contenuto omesso.",
            "metrics": {}, "tags": ["security", "redacted"], "redacted": True,
        })
    return findings


def _record_log_line(recorder: EventRecorder, line: str, source: str) -> None:
    event = classify_log_line(line, source=source)
    if event is not None:
        recorder.add_event(event)
    for finding in privacy_findings(line, source=source):
        recorder.add_event(finding)


class EventRecorder:
    def __init__(self, session_id: str, max_events: int = 2000) -> None:
        if max_events < 1:
            raise ValueError("max_events must be positive.")
        self.session_id = session_id
        self.max_events = max_events
        self.events: list[dict[str, Any]] = []
        self.samples: list[dict[str, Any]] = []
        self._fingerprints: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def add_event(self, event: dict[str, Any]) -> None:
        safe = _sanitize(event)
        safe.setdefault("ts", _now())
        safe.setdefault("session_id", self.session_id)
        safe.setdefault("redacted", True)
        signature_text = "|".join(
            str(safe.get(field, "")) for field in ("kind", "source", "message")
        ).casefold()
        fingerprint = hashlib.sha256(signature_text.encode("utf-8")).hexdigest()[:20]
        with self._lock:
            existing = self._fingerprints.get(fingerprint)
            if existing is not None:
                existing["occurrences"] += 1
                existing["last_seen"] = safe["ts"]
                if safe.get("metrics"):
                    existing["metrics"] = safe["metrics"]
                return
            safe["fingerprint"] = fingerprint
            safe["occurrences"] = 1
            safe["first_seen"] = safe["ts"]
            safe["last_seen"] = safe["ts"]
            if len(self.events) >= self.max_events:
                removed = self.events.pop(0)
                self._fingerprints.pop(removed.get("fingerprint"), None)
            self.events.append(safe)
            self._fingerprints[fingerprint] = safe

    def add_sample(self, sample: dict[str, Any]) -> None:
        with self._lock:
            self.samples.append(_sanitize(sample))
            if len(self.samples) > 5000:
                del self.samples[:1000]

    def snapshot(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with self._lock:
            return list(self.events), list(self.samples)


class LogTail:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._file = None
        self._identity: tuple[int, int] | None = None
        self._open(start_at_end=True)

    def _open(self, *, start_at_end: bool) -> None:
        if not self.path.is_file():
            return
        stat = self.path.stat()
        self._identity = (stat.st_dev, stat.st_ino)
        self._file = self.path.open("r", encoding="utf-8", errors="replace")
        if start_at_end:
            self._file.seek(0, os.SEEK_END)

    def read_new_lines(self) -> list[str]:
        if not self.path.is_file():
            return []
        stat = self.path.stat()
        identity = (stat.st_dev, stat.st_ino)
        if self._file is None or identity != self._identity or self._file.tell() > stat.st_size:
            if self._file is not None:
                self._file.close()
            self._open(start_at_end=False)
        if self._file is None:
            return []
        lines = []
        for _ in range(1000):
            line = self._file.readline(65_537)
            if not line:
                break
            if len(line) > 65_536:
                while line and not line.endswith("\n"):
                    line = self._file.readline(65_537)
                continue
            lines.append(line)
        return lines

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


def _window_state(pid: int) -> tuple[bool | None, bool | None]:
    if os.name != "nt":
        return None, None
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found_visible = False
    found_hung = False
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def inspect(hwnd: int, _lparam: int) -> bool:
        nonlocal found_visible, found_hung
        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        if process_id.value == pid and user32.IsWindowVisible(hwnd):
            found_visible = True
            if user32.IsHungAppWindow(hwnd):
                found_hung = True
        return True

    user32.EnumWindows(callback_type(inspect), 0)
    return found_visible, found_hung


def _page_fault_count(pid: int) -> int | None:
    if os.name != "nt":
        return None
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x0400, False, pid)
    if not handle:
        return None
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        ok = psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb
        )
        return int(counters.PageFaultCount) if ok else None
    finally:
        kernel32.CloseHandle(handle)


def _gui_object_counts(pid: int) -> dict[str, int | None]:
    if os.name != "nt":
        return {"gdi_objects": None, "user_objects": None}
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    user32.GetGuiResources.restype = wintypes.DWORD
    process_handle = kernel32.OpenProcess(0x0400, False, pid)
    if not process_handle:
        return {"gdi_objects": None, "user_objects": None}
    try:
        return {
            "gdi_objects": int(user32.GetGuiResources(process_handle, 0)),
            "user_objects": int(user32.GetGuiResources(process_handle, 1)),
        }
    finally:
        kernel32.CloseHandle(process_handle)


def _probe_network(endpoint: str, ping_timeout: float = 1.5) -> dict[str, Any]:
    host, _, raw_port = endpoint.rpartition(":")
    if not host:
        host, raw_port = endpoint, "443"
    try:
        port = int(raw_port)
    except ValueError:
        return {"endpoint": _redact(endpoint), "error": "invalid_port"}
    result: dict[str, Any] = {"endpoint": _redact(endpoint), "ts": _now()}
    try:
        started = time.perf_counter()
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        result["dns_ms"] = round((time.perf_counter() - started) * 1000, 1)
        raw_socket = None
        last_connect_error: OSError | None = None
        started = time.perf_counter()
        for index, address_info in enumerate(addresses):
            try:
                raw_socket = socket.create_connection(address_info[4], timeout=ping_timeout)
                result["address_family"] = "ipv6" if address_info[0] == socket.AF_INET6 else "ipv4"
                if index:
                    result["ipv6_fallback"] = True
                break
            except OSError as exc:
                last_connect_error = exc
        result["tcp_ms"] = round((time.perf_counter() - started) * 1000, 1)
        if raw_socket is None:
            raise last_connect_error or OSError("no address connected")
        with raw_socket:
            if port == 443:
                started = time.perf_counter()
                with ssl.create_default_context().wrap_socket(
                    raw_socket, server_hostname=host
                ):
                    result["tls_ms"] = round((time.perf_counter() - started) * 1000, 1)
    except socket.gaierror as exc:
        result["error"] = "dns_error"
        result["detail"] = _redact(str(exc))
    except ssl.SSLError as exc:
        result["error"] = "tls_error"
        result["detail"] = _redact(str(exc))
    except (OSError, TimeoutError) as exc:
        result["error"] = "connect_error"
        result["detail"] = _redact(str(exc))

    ping = shutil.which("ping")
    if ping:
        args = [ping, "-n", "1", "-w", str(int(ping_timeout * 1000)), host] if os.name == "nt" else [
            ping, "-c", "1", "-W", str(max(1, int(ping_timeout))), host
        ]
        try:
            completed = subprocess.run(
                args, capture_output=True, text=True, timeout=ping_timeout + 1,
                check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = completed.stdout + completed.stderr
            match = re.search(r"(?:time|tempo)[=<]\s*([\d.]+)\s*ms", text, re.I)
            result["ping_ms"] = float(match.group(1)) if match else None
            result["packet_loss_pct"] = 0 if completed.returncode == 0 else 100
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["ping_error"] = type(exc).__name__
    return result


def _wifi_signal_snapshot() -> int | None:
    if os.name != "nt":
        return None
    netsh = shutil.which("netsh")
    if not netsh:
        return None
    try:
        proc = subprocess.run(
            [netsh, "wlan", "show", "interfaces"],
            capture_output=True, text=True, timeout=2, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None
    match = re.search(r"(?im)^\s*(?:Signal|Segnale)\s*:\s*(\d{1,3})\s*%", proc.stdout)
    if not match:
        return None
    return max(0, min(100, int(match.group(1))))


def _gpu_snapshot() -> dict[str, Any]:
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {"available": False, "reason": "nvidia-smi not found"}
    fields = (
        "name,driver_version,utilization.gpu,memory.used,memory.total,"
        "temperature.gpu,power.draw,clocks_throttle_reasons.active"
    )
    try:
        proc = subprocess.run(
            [executable, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode:
            return {"available": False, "reason": "nvidia-smi query failed"}
        rows = []
        for line in proc.stdout.splitlines():
            values = [part.strip() for part in line.split(",")]
            if len(values) >= 8:
                rows.append(dict(zip(
                    ("name", "driver", "utilization_pct", "vram_used_mb", "vram_total_mb",
                     "temperature_c", "power_w", "throttle_reasons"),
                    values,
                    strict=False,
                )))
        return {"available": bool(rows), "devices": rows}
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "reason": "nvidia-smi unavailable"}


def _active_throttle_reason(value: Any) -> bool:
    normalized = str(value or "").strip().casefold()
    return normalized not in {
        "",
        "not active",
        "n/a",
        "0",
        "0x0",
        "0x0000000000000000",
    }


def environment_snapshot(cwd: Path) -> dict[str, Any]:
    battery = None
    try:
        value = psutil.sensors_battery()
        if value is not None:
            battery = {
                "percent": round(value.percent, 1),
                "plugged": value.power_plugged,
                "seconds_left": value.secsleft if value.secsleft >= 0 else None,
            }
    except (AttributeError, OSError, psutil.Error):
        pass

    snapshot: dict[str, Any] = {
        "os": platform.platform(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "python": sys.version.split()[0],
        "locale": os.environ.get("LANG") or os.environ.get("LC_ALL") or "unknown",
        "timezone": str(datetime.now().astimezone().tzinfo),
        "encoding": sys.getfilesystemencoding(),
        "processor": platform.processor(),
        "logical_cpu_count": psutil.cpu_count(),
        "physical_cpu_count": psutil.cpu_count(logical=False),
        "cwd": _redact(str(cwd)),
        "env_variable_names": sorted(
            key for key in os.environ
            if key.upper() in {"PATH", "TEMP", "TMP", "VIRTUAL_ENV", "QT_QPA_PLATFORM"}
        ),
        "battery": battery,
        "gpu": _gpu_snapshot(),
        "dpi": None,
        "power_plan": None,
    }
    if os.name == "nt":
        with contextlib.suppress(AttributeError, OSError):
            snapshot["dpi"] = int(ctypes.windll.user32.GetDpiForSystem())
        powercfg = shutil.which("powercfg")
        if powercfg:
            try:
                proc = subprocess.run(
                    [powercfg, "/getactivescheme"], capture_output=True, text=True,
                    timeout=2, check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0:
                    snapshot["power_plan"] = _redact(proc.stdout.strip())
            except (OSError, subprocess.TimeoutExpired):
                pass
    return _sanitize(snapshot)


class ProcessMonitor:
    def __init__(
        self,
        process: subprocess.Popen[str],
        recorder: EventRecorder,
        *,
        interval: float = 2.0,
        network_interval: float = 15.0,
        endpoints: list[str] | None = None,
        cpu_threshold: float = 85.0,
        ram_threshold: float = 90.0,
        environment: dict[str, Any] | None = None,
        cwd: Path | None = None,
    ) -> None:
        self.process = process
        self.recorder = recorder
        self.interval = interval
        self.network_interval = network_interval
        self.endpoints = (
            endpoints if endpoints is not None else ["generativelanguage.googleapis.com:443"]
        )
        self.cpu_threshold = cpu_threshold
        self.ram_threshold = ram_threshold
        self.environment = environment or {}
        self.cwd = cwd or Path.cwd()
        self.started = time.monotonic()
        self._last_network = 0.0
        self._cpu_high_count = 0
        self._ram_high_count = 0
        self._hung_count = 0
        self._last_sample = self.started
        self._rss_history: list[tuple[float, int]] = []
        self._disk_previous: tuple[float, int, int] | None = None
        self._thread_previous: dict[tuple[int, int], tuple[float, float]] = {}
        self._handle_history: list[tuple[float, int, int, int]] = []
        self._startup_reported = False
        self._ping_history: dict[str, list[float]] = {}
        self._gpu_event_checked = False

    def _process_tree(self) -> list[psutil.Process]:
        try:
            root = psutil.Process(self.process.pid)
            return [root, *root.children(recursive=True)]
        except (psutil.Error, OSError):
            return []

    def _thread_metrics(self, proc: psutil.Process, interval: float) -> list[dict[str, Any]]:
        result = []
        try:
            threads = proc.threads()
        except (psutil.Error, OSError):
            return result
        for thread in threads:
            key = (proc.pid, thread.id)
            previous = self._thread_previous.get(key)
            current = (thread.user_time, thread.system_time)
            cpu_pct = None
            if previous is not None and interval > 0:
                cpu_pct = round(max(0.0, sum(current) - sum(previous)) / interval * 100, 1)
            self._thread_previous[key] = current
            result.append({"tid": thread.id, "cpu_pct": cpu_pct})
        active_ids = {thread.id for thread in threads}
        for key in [key for key in self._thread_previous if key[0] == proc.pid and key[1] not in active_ids]:
            self._thread_previous.pop(key, None)
        return sorted(
            (item for item in result if item["cpu_pct"] is not None),
            key=lambda item: item["cpu_pct"],
            reverse=True,
        )[:20]

    def _sample_processes(self, now: float, interval: float) -> tuple[list[dict[str, Any]], int]:
        details = []
        total_rss = 0
        for proc in self._process_tree():
            try:
                gui_counts = _gui_object_counts(proc.pid)
                with proc.oneshot():
                    cpu = proc.cpu_percent(interval=None)
                    memory = proc.memory_info()
                    try:
                        private = proc.memory_full_info().uss
                    except (psutil.Error, OSError, AttributeError):
                        private = None
                    io = proc.io_counters()
                    thread_count = proc.num_threads()
                    handles = proc.num_handles() if hasattr(proc, "num_handles") else None
                    ctx = proc.num_ctx_switches()
                    faults = _page_fault_count(proc.pid)
                    name = proc.name()
                    parent_pid = proc.ppid()
                    status = proc.status()
                    try:
                        priority = proc.nice()
                    except (psutil.Error, OSError):
                        priority = None
                    try:
                        affinity = proc.cpu_affinity()
                    except (psutil.Error, OSError, AttributeError):
                        affinity = None
                total_rss += memory.rss
                details.append({
                    "pid": proc.pid,
                    "parent_pid": parent_pid,
                    "name": _redact(name),
                    "status": status,
                    "cpu_pct": round(cpu, 1),
                    "priority": priority,
                    "cpu_affinity": affinity[:64] if affinity is not None else None,
                    "working_set_bytes": memory.rss,
                    "private_bytes": private,
                    "handles": handles,
                    **gui_counts,
                    "threads": thread_count,
                    "page_faults": faults,
                    "context_switches": ctx.voluntary + ctx.involuntary,
                    "disk_read_bytes": io.read_bytes,
                    "disk_write_bytes": io.write_bytes,
                    "thread_cpu": self._thread_metrics(proc, interval),
                })
            except (psutil.Error, OSError, PermissionError):
                continue
        return details, total_rss

    def _sample_disk(self, now: float) -> dict[str, Any]:
        try:
            usage = shutil.disk_usage(self.cwd)
            counters = psutil.disk_io_counters()
            result: dict[str, Any] = {
                "free_bytes": usage.free,
                "total_bytes": usage.total,
                "used_pct": round(usage.used / usage.total * 100, 1) if usage.total else 0,
            }
            if counters is not None:
                if self._disk_previous is not None:
                    prev_time, prev_read, prev_write = self._disk_previous
                    elapsed = max(0.001, now - prev_time)
                    result["read_bytes_per_sec"] = round((counters.read_bytes - prev_read) / elapsed)
                    result["write_bytes_per_sec"] = round((counters.write_bytes - prev_write) / elapsed)
                self._disk_previous = (now, counters.read_bytes, counters.write_bytes)
            return result
        except (OSError, psutil.Error):
            return {}

    def _emit(self, kind: str, severity: str, message: str, metrics: dict[str, Any] | None = None) -> None:
        self.recorder.add_event({
            "ts": _now(), "kind": kind, "severity": severity,
            "category": _category(kind), "source": "diagnostic_agent",
            "message": message, "metrics": metrics or {},
            "correlation_id": self.recorder.session_id,
            "session_id": self.recorder.session_id, "tags": ["automatic"],
            "redacted": True,
        })

    def sample(self) -> None:
        now = time.monotonic()
        interval = max(0.001, now - self._last_sample)
        self._last_sample = now
        processes, total_rss = self._sample_processes(now, interval)
        cpu_pct = psutil.cpu_percent(interval=None)
        per_cpu = psutil.cpu_percent(interval=None, percpu=True)
        memory = psutil.virtual_memory()
        try:
            system_disk = psutil.disk_io_counters()
            system_disk_counters = (
                [system_disk.read_bytes, system_disk.write_bytes] if system_disk else None
            )
        except psutil.Error:
            system_disk_counters = None
        sample = {
            "ts": _now(),
            "elapsed_sec": round(now - self.started, 2),
            "system_cpu_pct": cpu_pct,
            "cpu_per_core_pct": [round(item, 1) for item in per_cpu],
            "system_ram_pct": memory.percent,
            "system_ram_available_bytes": memory.available,
            "target_tree_rss_bytes": total_rss,
            "target_tree_cpu_pct": round(sum(item["cpu_pct"] for item in processes), 1),
            "processes": processes,
            "target_tree_handles": sum(item.get("handles") or 0 for item in processes),
            "target_tree_gdi_objects": sum(item.get("gdi_objects") or 0 for item in processes),
            "target_tree_user_objects": sum(item.get("user_objects") or 0 for item in processes),
            "disk": self._sample_disk(now),
            "disk_io_counters": system_disk_counters,
            "ui_visible": None,
            "ui_hung": None,
        }
        try:
            visible, hung = _window_state(self.process.pid)
            sample["ui_visible"] = visible
            sample["ui_hung"] = hung
        except (AttributeError, OSError):
            visible, hung = None, None
        if hung:
            self._hung_count += 1
            if self._hung_count >= 2:
                self._emit("ui_freeze", "error", "La finestra dell'applicazione risulta non responsiva per più campioni.")
        else:
            self._hung_count = 0
        if visible is True and not self._startup_reported:
            self._startup_reported = True
            startup_sec = round(now - self.started, 2)
            sample["startup_sec"] = startup_sec
            if startup_sec >= 15:
                self._emit(
                    "startup_lento", "warning",
                    "La prima finestra visibile è arrivata dopo 15 secondi.",
                    {"startup_sec": startup_sec},
                )
        if os.name == "nt" and visible is False and now - self.started >= 15 and not self._startup_reported:
            self._startup_reported = True
            self._emit(
                "startup_lento", "warning",
                "Nessuna finestra visibile rilevata entro 15 secondi.",
                {"elapsed_sec": round(now - self.started, 2)},
            )

        tree_cpu_pct = sample["target_tree_cpu_pct"]
        if cpu_pct >= self.cpu_threshold or tree_cpu_pct >= self.cpu_threshold:
            self._cpu_high_count += 1
            if self._cpu_high_count == 3:
                self._emit(
                    "risorsa_cpu", "warning",
                    "CPU di sistema o del processo monitorato alta in campioni consecutivi.",
                    {"system_cpu_pct": cpu_pct, "target_tree_cpu_pct": tree_cpu_pct},
                )
        else:
            self._cpu_high_count = 0
        if memory.percent >= self.ram_threshold:
            self._ram_high_count += 1
            if self._ram_high_count == 3:
                self._emit("risorsa_ram", "warning", "Memoria di sistema vicina alla soglia configurata.", {"system_ram_pct": memory.percent})
        else:
            self._ram_high_count = 0
        if sample["disk"].get("used_pct", 0) >= 95:
            self._emit(
                "disk_full", "error", "Il volume di lavoro ha meno del 5% di spazio libero.",
                {"disk_used_pct": sample["disk"]["used_pct"], "free_bytes": sample["disk"].get("free_bytes")},
            )

        self._rss_history.append((now, total_rss))
        self._rss_history = [item for item in self._rss_history if now - item[0] <= 180]
        if len(self._rss_history) >= 6 and self._rss_history[-1][0] - self._rss_history[0][0] >= 60:
            increase = self._rss_history[-1][1] - self._rss_history[0][1]
            duration = self._rss_history[-1][0] - self._rss_history[0][0]
            slope_mb_min = (increase / (1024 * 1024)) / (duration / 60)
            if slope_mb_min >= 2:
                self._emit(
                    "memory_leak_sospetto", "warning",
                    "Crescita RSS sostenuta; indicazione euristica, da verificare.",
                    {"growth_mb_per_min": round(slope_mb_min, 2)},
                )
        self._handle_history.append((
            now,
            sample["target_tree_handles"],
            sample["target_tree_gdi_objects"],
            sample["target_tree_user_objects"],
        ))
        self._handle_history = [item for item in self._handle_history if now - item[0] <= 180]
        if len(self._handle_history) >= 6 and self._handle_history[-1][0] - self._handle_history[0][0] >= 60:
            elapsed_min = (self._handle_history[-1][0] - self._handle_history[0][0]) / 60
            growth = [
                self._handle_history[-1][index] - self._handle_history[0][index]
                for index in (1, 2, 3)
            ]
            if growth[0] / elapsed_min >= 50 or max(growth[1:]) / elapsed_min >= 25:
                self._emit(
                    "handle_leak", "warning",
                    "Crescita sostenuta di handle o oggetti GDI/USER; indicazione euristica.",
                    {
                        "handles_growth_per_min": round(growth[0] / elapsed_min, 1),
                        "gdi_growth_per_min": round(growth[1] / elapsed_min, 1),
                        "user_growth_per_min": round(growth[2] / elapsed_min, 1),
                    },
                )

        late_by = interval - self.interval
        if late_by > max(0.75, self.interval):
            self._emit("monitor_sampling_lag", "warning", "Campionamento diagnostico in ritardo.", {"delay_sec": round(late_by, 2)})
        if now - self._last_network >= self.network_interval:
            self._last_network = now
            network_results = [_probe_network(endpoint) for endpoint in self.endpoints]
            sample["network"] = network_results
            wifi_signal = _wifi_signal_snapshot() if self.endpoints else None
            sample["wifi_signal_pct"] = wifi_signal
            if wifi_signal is not None and wifi_signal < 35:
                self._emit(
                    "wifi_debole", "warning",
                    "Segnale Wi-Fi debole rilevato; SSID non registrato.",
                    {"signal_pct": wifi_signal},
                )
            for result in network_results:
                if result.get("error") == "dns_error":
                    self._emit("dns_lento", "warning", "Risoluzione DNS non riuscita.", result)
                elif result.get("error") == "tls_error":
                    self._emit("tls_cert_invalid", "error", "Handshake TLS fallito o certificato non valido.", result)
                elif result.get("error") == "connect_error":
                    self._emit("offline_transition", "warning", "Connessione TCP all'endpoint fallita.", result)
                if result.get("dns_ms") is not None and result["dns_ms"] >= 300:
                    self._emit("dns_lento", "warning", "Risoluzione DNS lenta verso l'endpoint.", result)
                if result.get("tcp_ms") is not None and result["tcp_ms"] >= 500:
                    self._emit("network_latency", "warning", "Connessione TCP lenta verso l'endpoint.", result)
                if result.get("tls_ms") is not None and result["tls_ms"] >= 1000:
                    self._emit("network_latency", "warning", "Handshake TLS lento verso l'endpoint.", result)
                if result.get("ping_ms") is not None and result["ping_ms"] >= 200:
                    self._emit("jitter_alto", "warning", "Ping elevato verso l'endpoint configurato.", result)
                if result.get("ping_ms") is not None:
                    history = self._ping_history.setdefault(result["endpoint"], [])
                    history.append(float(result["ping_ms"]))
                    del history[:-5]
                    if len(history) >= 3 and statistics.pstdev(history) >= 50:
                        self._emit(
                            "jitter_alto", "warning",
                            "Variabilità del ping elevata negli ultimi campioni.",
                            {"endpoint": result["endpoint"], "jitter_ms": round(statistics.pstdev(history), 1)},
                        )
                if result.get("packet_loss_pct", 0) > 0:
                    self._emit("packet_loss", "warning", "Ping senza risposta verso l'endpoint configurato.", result)

        if not self._gpu_event_checked:
            self._gpu_event_checked = True
            devices = self.environment.get("gpu", {}).get("devices", [])
            active_reasons = [
                device.get("throttle_reasons") for device in devices
                if _active_throttle_reason(device.get("throttle_reasons"))
            ]
            if active_reasons:
                self._emit(
                    "thermal_throttling", "warning",
                    "Il driver NVIDIA segnala cause attive di limitazione termica o energetica.",
                    {"throttle_reasons": active_reasons},
                )

        self.recorder.add_sample(sample)
def _read_stdout(
    stream: Any, recorder: EventRecorder, done: threading.Event
) -> None:
    try:
        while True:
            line = stream.readline(65_536)
            if not line:
                break
            _record_log_line(recorder, line, "stdout")
    except (OSError, ValueError):
        if not stream.closed:
            _LOG.exception("Errore nella lettura stdout del processo monitorato")
    finally:
        done.set()
        stream.close()


def _correlations(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    correlations: list[dict[str, Any]] = []
    pairs = (
        ({"risorsa_cpu", "ui_freeze", "latenza_ui", "event_loop_lag"}, "CPU alta può contribuire alla latenza o al blocco UI."),
        ({"jitter_alto", "packet_loss", "offline_transition", "timeout", "mcp_timeout"}, "Connettività instabile può contribuire a timeout o errori MCP."),
        ({"mcp_failure", "mcp_timeout", "tool_call_failed"}, "Errore MCP e fallimento tool sono compatibili con una cascata di chiamate."),
    )
    for kinds, explanation in pairs:
        pairs_found = []
        for index, first in enumerate(events):
            if first.get("kind") not in kinds:
                continue
            try:
                first_time = datetime.fromisoformat(
                    str(first.get("last_seen") or first.get("ts")).replace("Z", "+00:00")
                )
            except (TypeError, ValueError):
                continue
            for second in events[index + 1:]:
                if second.get("kind") not in kinds or second.get("kind") == first.get("kind"):
                    continue
                try:
                    second_time = datetime.fromisoformat(
                        str(second.get("last_seen") or second.get("ts")).replace("Z", "+00:00")
                    )
                except (TypeError, ValueError):
                    continue
                if first_time.tzinfo is None:
                    first_time = first_time.replace(tzinfo=UTC)
                if second_time.tzinfo is None:
                    second_time = second_time.replace(tzinfo=UTC)
                if abs((second_time - first_time).total_seconds()) <= 30:
                    pairs_found.extend((first, second))
        matches = list({event.get("fingerprint"): event for event in pairs_found}.values())
        if matches:
            correlations.append({
                "probable_cause": explanation,
                "events": [event["fingerprint"] for event in matches[:10]],
                "confidence": "bassa" if len(matches) == 2 else "media",
            })
    return correlations


def _recommendations(events: list[dict[str, Any]]) -> list[str]:
    recommendations: list[str] = []
    kinds = {event.get("kind") for event in events}
    if "risorsa_cpu" in kinds:
        recommendations.append("Profilare le funzioni/processi che coincidono con i picchi CPU; confrontare il dato per thread.")
    if "memory_leak_sospetto" in kinds:
        recommendations.append("Ripetere una sessione più lunga e verificare heap/RSS: la crescita rilevata è solo euristica.")
    if kinds & {"mcp_timeout", "mcp_failure", "mcp_connection_failed", "http_5xx", "rate_limit"}:
        recommendations.append("Confrontare timeout MCP/LLM con DNS, TCP e TLS dell'endpoint reale e controllare retry/rate limit.")
    if kinds & {"packet_loss", "jitter_alto", "offline_transition", "dns_lento", "tls_cert_invalid"}:
        recommendations.append("Verificare rete, proxy/VPN e certificati; confrontare le probe con i log del provider.")
    if kinds & {"ui_freeze", "monitor_sampling_lag"}:
        recommendations.append("Riprodurre il blocco e correlare UI, thread CPU, code e log dell'applicazione.")
    if kinds & {"secret_in_log", "pii_redaction_failed", "prompt_injection_sospetto"}:
        recommendations.append("Controllare la redazione nel punto di origine; non condividere il log non redatto.")
    if "package_install_failed" in kinds:
        recommendations.append("Verificare dipendenza, ambiente virtuale e output pip localmente; il report non conserva lo stderr grezzo.")
    if not recommendations and events:
        recommendations.append("Esaminare la timeline e aggiungere eventi semantici nei componenti senza telemetria.")
    if not events:
        recommendations.append("Nessuna anomalia automatica: aggiungere eventi semantici per misurare audio, LLM e task UX.")
    return recommendations[:8]


def build_report(
    recorder: EventRecorder,
    *,
    executable: Path,
    started_at: str,
    ended_at: str,
    exit_code: int | None,
    environment: dict[str, Any],
) -> dict[str, Any]:
    events, samples = recorder.snapshot()
    severities = Counter(event.get("severity", "info") for event in events)
    categories = Counter(event.get("category", _category(event.get("kind", ""))) for event in events)
    penalty = (
        min(50, severities["critical"] * 25)
        + min(32, severities["error"] * 8)
        + min(15, round(severities["warning"] * 0.25))
    )
    score = max(0, 100 - penalty)
    if any(event.get("kind") == "task_success" for event in events):
        score = min(100, score + 2)
    top_events = sorted(
        events,
        key=lambda event: (
            {"critical": 4, "error": 3, "warning": 2, "info": 1}.get(event.get("severity"), 0),
            event.get("occurrences", 1),
        ),
        reverse=True,
    )[:5]
    cpu_values = [sample["system_cpu_pct"] for sample in samples if isinstance(sample.get("system_cpu_pct"), (int, float))]
    ram_values = [sample["system_ram_pct"] for sample in samples if isinstance(sample.get("system_ram_pct"), (int, float))]
    process_metrics = [
        process for sample in samples for process in sample.get("processes", [])
    ]
    peak_process_cpu: dict[str, float] = {}
    process_cpu_values: dict[str, list[float]] = {}
    for process in process_metrics:
        name = process.get("name", "unknown")
        cpu_value = float(process.get("cpu_pct", 0))
        peak_process_cpu[name] = max(peak_process_cpu.get(name, 0), cpu_value)
        process_cpu_values.setdefault(name, []).append(cpu_value)
    tree_cpu_values = [
        sum(float(process.get("cpu_pct", 0)) for process in sample.get("processes", []))
        for sample in samples
    ]
    thread_peaks: dict[str, float] = {}
    for process in process_metrics:
        for thread in process.get("thread_cpu", []):
            key = f"{process.get('name', 'unknown')}:{thread.get('tid')}"
            thread_peaks[key] = max(
                thread_peaks.get(key, 0), float(thread.get("cpu_pct") or 0)
            )
    startup_samples = [
        sample["startup_sec"] for sample in samples
        if isinstance(sample.get("startup_sec"), (int, float))
    ]
    shutdown_started = next(
        (event for event in events if event.get("kind") == "shutdown_started"),
        None,
    )
    shutdown_sec = None
    if shutdown_started:
        with contextlib.suppress(ValueError):
            shutdown_at = datetime.fromisoformat(
                str(shutdown_started.get("ts")).replace("Z", "+00:00")
            )
            ended = datetime.fromisoformat(ended_at)
            if shutdown_at.tzinfo is None:
                shutdown_at = shutdown_at.replace(tzinfo=UTC)
            if ended.tzinfo is None:
                ended = ended.replace(tzinfo=UTC)
            shutdown_sec = round(max(0, (ended - shutdown_at).total_seconds()), 2)

    duration = max(0.0, (datetime.fromisoformat(ended_at) - datetime.fromisoformat(started_at)).total_seconds())
    return _sanitize({
        "schema_version": 1,
        "session_id": recorder.session_id,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_sec": round(duration, 2),
        "executable": _redact(str(executable)),
        "exit_code": exit_code,
        "health_score": score,
        "summary": {
            "events_total_unique": len(events),
            "events_total_occurrences": sum(event.get("occurrences", 1) for event in events),
            "by_severity": dict(severities),
            "by_category": {category: categories.get(category, 0) for category in _CATEGORIES},
            "samples": len(samples),
            "system_cpu_avg_pct": round(statistics.fmean(cpu_values), 1) if cpu_values else None,
            "system_cpu_peak_pct": max(cpu_values) if cpu_values else None,
            "system_ram_avg_pct": round(statistics.fmean(ram_values), 1) if ram_values else None,
            "system_ram_peak_pct": max(ram_values) if ram_values else None,
            "peak_process_cpu_pct": peak_process_cpu,
            "average_process_cpu_pct": {
                name: round(statistics.fmean(values), 1)
                for name, values in process_cpu_values.items()
            },
            "target_tree_cpu_avg_pct": round(statistics.fmean(tree_cpu_values), 1) if tree_cpu_values else None,
            "target_tree_cpu_peak_pct": max(tree_cpu_values) if tree_cpu_values else None,
            "peak_thread_cpu_pct": thread_peaks,
            "startup_sec": startup_samples[0] if startup_samples else None,
            "shutdown_sec_from_event": shutdown_sec,
            "last_sample": samples[-1] if samples else {},
        },
        "top_issues": top_events,
        "recommendations": _recommendations(events),
        "timeline": events,
        "correlations": _correlations(events),
        "environment": environment,
        "coverage": {
            "automatic": [
                "process tree CPU/RAM/private bytes/handles/threads/context switches/page faults",
                "system CPU/RAM/disk usage and I/O counters",
                "DNS/TCP/TLS/ping to configured endpoints",
                "Windows visible-window hang checks and exit code",
                "session log/stdout event parsing, deduplication and basic correlations",
            ],
            "requires_application_events": [
                "ASR/TTS/audio quality, model tokens/cost, tool schema, task success, security findings",
                "event-loop lag inside the application and exact startup/shutdown component timings",
            ],
            "not_available_or_optional": [
                "GPU/VRAM/thermal data without a compatible nvidia-smi driver",
                "ETW, packet capture, detailed disk queue/latency and antivirus attribution",
            ],
        },
        "privacy": {
            "redaction_enabled": True,
            "redacted_fields": ["authorization/token/password/secret/api_key", "email", "user profile path", "audio/transcript/prompt fields"],
            "arbitrary_environment_values_captured": False,
            "raw_stdout_saved": False,
        },
    })


def render_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# JARVIS — recap diagnostico",
        "",
        f"- Sessione: `{report['session_id']}`",
        f"- Avvio: {report['started_at']}",
        f"- Fine: {report['ended_at']}",
        f"- Durata: {report['duration_sec']} s",
        f"- Exit code: `{report['exit_code']}`",
        f"- Health score: **{report['health_score']}/100**",
        f"- EXE: `{report['executable']}`",
        "",
        "## Executive summary",
        "",
        f"{summary['events_total_unique']} eventi distinti, {summary['events_total_occurrences']} occorrenze; "
        f"{summary['samples']} campioni di risorse.",
        "",
        "## Prestazioni e risorse",
        "",
        f"- CPU sistema media/picco: {summary['system_cpu_avg_pct']}% / {summary['system_cpu_peak_pct']}%",
        f"- RAM sistema media/picco: {summary['system_ram_avg_pct']}% / {summary['system_ram_peak_pct']}%",
        f"- Startup finestra / shutdown da evento: {summary['startup_sec']} s / {summary['shutdown_sec_from_event']} s",
        f"- Picco CPU per processo: `{json.dumps(summary['peak_process_cpu_pct'], ensure_ascii=False)}`",
        f"- Media CPU per processo: `{json.dumps(summary['average_process_cpu_pct'], ensure_ascii=False)}`",
        f"- Picco CPU per thread: `{json.dumps(summary['peak_thread_cpu_pct'], ensure_ascii=False)}`",
        "",
        "## Top 5 problemi",
        "",
    ]
    if report["top_issues"]:
        for index, event in enumerate(report["top_issues"], 1):
            lines.append(
                f"{index}. **{event['severity'].upper()} — `{event['kind']}`** "
                f"({event.get('occurrences', 1)}x): {event['message']}"
            )
    else:
        lines.append("Nessun problema rilevato dai segnali disponibili.")
    lines.extend(["", "## Conteggi per categoria e severità", ""])
    lines.append(f"- Severità: `{json.dumps(summary['by_severity'], ensure_ascii=False)}`")
    lines.append(f"- Categorie: `{json.dumps(summary['by_category'], ensure_ascii=False)}`")
    lines.extend(["", "## Correlazioni e causa probabile", ""])
    if report["correlations"]:
        for item in report["correlations"]:
            lines.append(f"- {item['probable_cause']} (confidenza {item['confidence']})")
    else:
        lines.append("Dati insufficienti per una correlazione significativa.")
    lines.extend(["", "## Raccomandazioni", ""])
    lines.extend(f"- {item}" for item in report["recommendations"])
    lines.extend([
        "",
        "## Snapshot ambiente",
        "",
        f"- Sistema: {report['environment'].get('os')}",
        f"- Python agente: {report['environment'].get('python')}",
        f"- CPU logiche: {report['environment'].get('logical_cpu_count')}",
        f"- GPU: `{json.dumps(report['environment'].get('gpu'), ensure_ascii=False)}`",
        "",
        "## Privacy",
        "",
        "- Redazione attiva; valori arbitrari delle variabili d'ambiente e stdout grezzo non vengono salvati.",
        "- I dati raccolti sono locali e i messaggi sono deduplicati per fingerprint.",
        "",
        "## Copertura e limiti",
        "",
    ])
    for label, key in (
        ("Automatico", "automatic"),
        ("Richiede eventi applicativi", "requires_application_events"),
        ("Non disponibile/opzionale", "not_available_or_optional"),
    ):
        lines.append(f"### {label}")
        lines.extend(f"- {item}" for item in report["coverage"][key])
        lines.append("")
    lines.extend(["## Timeline eventi", ""])
    for event in report["timeline"]:
        lines.append(
            f"- `{event['ts']}` **{event['severity'].upper()}** `{event['kind']}` "
            f"({event.get('occurrences', 1)}x) — {event['message']}"
        )
    return "\n".join(lines).rstrip() + "\n"


def write_report(report: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = f"jarvis-recap-{stamp}-{report['session_id'][:8]}"
    json_path = output_dir / f"{stem}.json"
    markdown_path = output_dir / f"{stem}.md"
    payloads = (
        (json_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
        (markdown_path, render_markdown(report)),
    )
    for destination, content in payloads:
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", newline="\n", dir=output_dir,
                prefix=f".{destination.name}.", delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                stream.write(content)
            os.replace(temp_path, destination)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()
    return markdown_path, json_path


def default_output_dir() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop" / "jarvis recap"


def _terminate_owned_tree(process: subprocess.Popen[str]) -> None:
    try:
        root = psutil.Process(process.pid)
        descendants = root.children(recursive=True)
    except (psutil.Error, OSError):
        descendants = []
        root = None
    for child in reversed(descendants):
        try:
            child.terminate()
        except (psutil.Error, OSError):
            continue
    if root is not None:
        with contextlib.suppress(psutil.Error, OSError):
            root.terminate()
        _gone, alive = psutil.wait_procs([*descendants, root], timeout=5)
        for child in alive:
            try:
                child.kill()
            except (psutil.Error, OSError):
                continue
        psutil.wait_procs(alive, timeout=2)
    elif process.poll() is None:
        process.terminate()


def monitor_executable(
    executable: Path,
    *,
    arguments: list[str] | None = None,
    cwd: Path | None = None,
    output_dir: Path | None = None,
    watch_log: Path | None = None,
    sample_interval: float = 2.0,
    network_interval: float = 15.0,
    endpoints: list[str] | None = None,
    max_duration: float | None = None,
    cpu_threshold: float = 85.0,
    ram_threshold: float = 90.0,
) -> tuple[Path, Path]:
    executable = executable.expanduser().resolve(strict=True)
    if executable.suffix.casefold() == ".lnk":
        shortcut = executable
        target, shortcut_arguments, shortcut_cwd = _resolve_windows_shortcut(shortcut)
        if target.suffix.casefold() in {".bat", ".cmd"}:
            raise ValueError(
                "Il collegamento punta a uno script batch: usare un collegamento che avvii "
                "direttamente JARVIS per evitare un ciclo di avvio."
            )
        executable = target.expanduser().resolve(strict=True)
        arguments = [*shortcut_arguments, *(arguments or [])]
        if cwd is None:
            cwd = shortcut_cwd or shortcut.parent
    if not executable.is_file():
        raise ValueError(f"Executable is not a file: {executable}")
    if sample_interval < 0.25 or network_interval < 1:
        raise ValueError("Sampling intervals are too small.")
    if max_duration is not None and max_duration <= 0:
        raise ValueError("max_duration must be greater than zero.")
    if not 0 <= cpu_threshold <= 100 or not 0 <= ram_threshold <= 100:
        raise ValueError("Resource thresholds must be between 0 and 100.")
    work_dir = (cwd or executable.parent).expanduser().resolve(strict=True)
    log_path = watch_log or work_dir / "logs" / "jarvis.session.jsonl"
    tail = LogTail(log_path)
    session_id = uuid.uuid4().hex
    recorder = EventRecorder(session_id)
    started_at = _now()
    environment = environment_snapshot(work_dir)
    command = [str(executable), *(arguments or [])]
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen(
        command, cwd=work_dir, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=flags,
    )
    stdout_done = threading.Event()
    stdout_thread = threading.Thread(
        target=_read_stdout,
        args=(process.stdout, recorder, stdout_done),
        name="jarvis-diagnostic-stdout",
        daemon=True,
    )
    stdout_thread.start()
    monitor = ProcessMonitor(
        process, recorder, interval=sample_interval,
        network_interval=network_interval, endpoints=endpoints,
        cpu_threshold=cpu_threshold, ram_threshold=ram_threshold,
        environment=environment, cwd=work_dir,
    )
    start_clock = time.monotonic()
    interrupted = False
    try:
        while process.poll() is None:
            monitor.sample()
            for line in tail.read_new_lines():
                _record_log_line(recorder, line, log_path.name)
            if max_duration is not None and time.monotonic() - start_clock >= max_duration:
                recorder.add_event({
                    "ts": _now(), "kind": "monitor_timeout", "severity": "warning",
                    "category": "stability", "source": "diagnostic_agent",
                    "message": "Raggiunto il limite di durata del monitor; processo terminato dall'agente.",
                    "session_id": session_id, "redacted": True,
                })
                _terminate_owned_tree(process)
                break
            time.sleep(sample_interval)
        exit_code = process.wait()
    except KeyboardInterrupt:
        interrupted = True
        recorder.add_event({
            "ts": _now(), "kind": "monitor_interrupted", "severity": "warning",
            "category": "stability", "source": "diagnostic_agent",
            "message": "Monitor interrotto da tastiera; terminazione del processo richiesto.",
            "session_id": session_id, "redacted": True,
        })
        _terminate_owned_tree(process)
        try:
            exit_code = process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            exit_code = process.wait()
    finally:
        for line in tail.read_new_lines():
            _record_log_line(recorder, line, log_path.name)
        tail.close()
        stdout_thread.join(timeout=2)
        if stdout_thread.is_alive() and process.stdout is not None:
            process.stdout.close()
            stdout_thread.join(timeout=1)

    if exit_code not in (0, None):
        recorder.add_event({
            "ts": _now(), "kind": "crash" if exit_code < 0 else "process_exit_error",
            "severity": "error", "category": "stability",
            "source": "diagnostic_agent", "message": f"Processo terminato con exit code {exit_code}.",
            "metrics": {"exit_code": exit_code}, "session_id": session_id,
            "redacted": True,
        })
    ended_at = _now()
    report = build_report(
        recorder, executable=executable, started_at=started_at,
        ended_at=ended_at, exit_code=exit_code,
        environment=environment,
    )
    if interrupted:
        report["monitor_interrupted"] = True
    return write_report(report, output_dir or default_output_dir())


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Avvia un EXE o un collegamento Windows e genera recap diagnostici locali."
    )
    parser.add_argument("executable", type=Path, help="Percorso dell'EXE o collegamento .lnk da monitorare.")
    parser.add_argument("--cwd", type=Path, help="Working directory (default: cartella dell'EXE).")
    parser.add_argument("--output-dir", type=Path, default=default_output_dir())
    parser.add_argument("--watch-log", type=Path, help="JSONL opzionale da seguire.")
    parser.add_argument("--sample-interval", type=float, default=2.0)
    parser.add_argument("--network-interval", type=float, default=15.0)
    parser.add_argument("--endpoint", action="append", dest="endpoints",
                        help="Host[:porta] da provare (ripetibile; default Gemini API).")
    parser.add_argument("--no-network", action="store_true",
                        help="Disabilita probe DNS/TCP/TLS/ping e lettura segnale Wi-Fi.")
    parser.add_argument("--max-duration", type=float, help="Limite opzionale in secondi.")
    parser.add_argument("--cpu-threshold", type=float, default=85.0)
    parser.add_argument("--ram-threshold", type=float, default=90.0)
    parser.add_argument("--args", nargs=argparse.REMAINDER, default=[],
                        help="Argomenti da passare all'EXE; metterli dopo --args.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        markdown_path, json_path = monitor_executable(
            args.executable, arguments=args.args, cwd=args.cwd,
            output_dir=args.output_dir, watch_log=args.watch_log,
            sample_interval=args.sample_interval, network_interval=args.network_interval,
            endpoints=[] if args.no_network else args.endpoints,
            max_duration=args.max_duration,
            cpu_threshold=args.cpu_threshold, ram_threshold=args.ram_threshold,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Errore agente diagnostico: {exc}", file=sys.stderr)
        return 2
    print(f"Recap Markdown: {markdown_path}")
    print(f"Recap JSON: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
