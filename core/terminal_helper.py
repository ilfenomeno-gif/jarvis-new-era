"""Fast terminal utilities, file/executable discovery, and Python runner."""

from __future__ import annotations

import ast
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from core.guardrails import (
    _BLOCKED_COMMAND,
    redact_sensitive,
    resolve_safe_path,
    trusted_internal_subprocess,
)

_DESTRUCTIVE_EXTRA = re.compile(
    r"(?:\bremove-item\b|\bclear-disk\b|\bstop-process\b|\bset-executionpolicy\b|"
    r"\binvoke-expression\b|\biex\b|\bsc(?:\.exe)?\s+delete\b|\bnet\s+user\b|"
    r"\bcipher(?:\.exe)?\s+/w\b|\bshred\b|\bmkfs\b)",
    re.IGNORECASE,
)

_SKIP_DIRS = frozenset({
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "$recycle.bin",
    "system volume information",
})

_MAX_OUTPUT_CHARS = 12_000


def default_workspace_dir() -> Path:
    """Return the default workspace directory for Jarvis-created Python scripts."""
    return Path.home() / "Documents" / "Jarvis" / "Workspace"


def is_destructive_command(command: str) -> tuple[bool, str]:
    """Return (True, reason) if command matches destructive or privilege-altering patterns."""
    text = str(command or "").strip()
    if not text:
        raise ValueError("command must not be empty.")
    match = _BLOCKED_COMMAND.search(text)
    if match:
        return True, f"Comando distruttivo o critico rilevato: {match.group(0)!r}"
    extra = _DESTRUCTIVE_EXTRA.search(text)
    if extra:
        return True, f"Comando PowerShell/sistema critico rilevato: {extra.group(0)!r}"
    return False, ""


def find_files(
    pattern: str = "*",
    root: str | None = None,
    max_results: int = 50,
    extensions: list[str] | None = None,
    time_budget_s: float = 8.0,
) -> dict[str, Any]:
    """Recursively find files matching a glob/substring pattern without blocking forever."""
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 500:
        raise ValueError("max_results must be an integer between 1 and 500.")
    base = Path(root).expanduser().resolve() if root else Path.cwd()
    if not base.exists() or not base.is_dir():
        raise FileNotFoundError(f"Directory not found: {base}")

    norm_pattern = (pattern or "*").strip().casefold()
    has_glob = any(ch in norm_pattern for ch in "*?[]")
    norm_exts = {
        ("." + ext.lstrip(".").casefold()) if ext.strip() else ""
        for ext in (extensions or [])
    } - {""}

    matches: list[dict[str, Any]] = []
    scanned = 0
    truncated = False
    deadline = time.monotonic() + max(0.5, float(time_budget_s))

    stack = [base]
    while stack:
        if time.monotonic() >= deadline or len(matches) >= max_results:
            truncated = True
            break
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                subdirs = []
                for entry in entries:
                    scanned += 1
                    name_low = entry.name.casefold()
                    if entry.is_dir(follow_symlinks=False):
                        if name_low not in _SKIP_DIRS:
                            subdirs.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    if norm_exts and Path(entry.name).suffix.casefold() not in norm_exts:
                        continue
                    matched = (
                        fnmatch.fnmatch(name_low, norm_pattern)
                        if has_glob
                        else norm_pattern in name_low
                    )
                    if matched:
                        try:
                            size = entry.stat().st_size
                        except OSError:
                            size = -1
                        matches.append({"path": entry.path, "name": entry.name, "size_bytes": size})
                        if len(matches) >= max_results:
                            truncated = True
                            break
                stack.extend(reversed(subdirs))
        except (OSError, PermissionError):
            continue

    return {
        "ok": True,
        "root": str(base),
        "pattern": pattern,
        "count": len(matches),
        "scanned": scanned,
        "truncated": truncated,
        "files": matches,
    }


def find_executable(name: str) -> dict[str, Any]:
    """Locate an executable on PATH or standard Windows installation folders."""
    raw = str(name or "").strip()
    if not raw or len(raw) > 160:
        raise ValueError("Executable name must contain 1-160 characters.")
    if any(sep in raw for sep in ("/", "\\", "..")):
        candidate = Path(raw).expanduser()
        found = [str(candidate.resolve())] if candidate.is_file() else []
        return {"ok": bool(found), "name": raw, "paths": found}

    candidates: list[str] = []
    direct = shutil.which(raw)
    if direct:
        candidates.append(str(Path(direct).resolve()))

    # Search all PATH entries + PATHEXT explicitly to find multiple installations
    exts = os.environ.get("PATHEXT", ".EXE;.CMD;.BAT;.COM").split(";")
    names_to_try = [raw] if Path(raw).suffix else [raw, *(raw + e for e in exts if e)]
    search_dirs: list[Path] = [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        val = os.environ.get(env_key)
        if val:
            base = Path(val)
            search_dirs.append(base)
            if env_key == "LocalAppData":
                search_dirs.append(base / "Programs")

    seen: set[str] = {c.casefold() for c in candidates}
    for folder in search_dirs:
        if not folder.is_dir():
            continue
        for target_name in names_to_try:
            probe = folder / target_name
            if probe.is_file():
                resolved = str(probe.resolve())
                key = resolved.casefold()
                if key not in seen:
                    seen.add(key)
                    candidates.append(resolved)

    return {"ok": bool(candidates), "name": raw, "paths": candidates[:20]}


def run_terminal_command(
    command: str,
    cwd: str | None = None,
    timeout: int = 60,
    shell: str = "powershell",
) -> dict[str, Any]:
    """Execute a terminal command cleanly and return bounded redacted output."""
    text = str(command or "").strip()
    if not text:
        raise ValueError("command must not be empty.")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 300:
        raise ValueError("timeout must be between 1 and 300 seconds.")
    work_dir = Path(cwd).expanduser().resolve() if cwd else Path.cwd()
    if not work_dir.exists() or not work_dir.is_dir():
        raise FileNotFoundError(f"Working directory not found: {work_dir}")

    shell_norm = str(shell or "powershell").strip().casefold()
    if shell_norm in {"pwsh", "powershell"}:
        ps_exe = "powershell.exe" if os.name == "nt" else (shutil.which("pwsh") or "pwsh")
        cmd_list = [ps_exe, "-NoProfile", "-Command", text]
    elif shell_norm == "cmd":
        cmd_list = ["cmd.exe", "/c", text]
    else:
        raise ValueError("shell must be powershell or cmd.")

    started = time.monotonic()
    with trusted_internal_subprocess():
        proc = subprocess.run(
            cmd_list,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    duration_ms = round((time.monotonic() - started) * 1000, 1)
    stdout = redact_sensitive(proc.stdout or "")
    stderr = redact_sensitive(proc.stderr or "")
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "cwd": str(work_dir),
        "duration_ms": duration_ms,
        "stdout": stdout[:_MAX_OUTPUT_CHARS],
        "stderr": stderr[:_MAX_OUTPUT_CHARS],
        "truncated": len(stdout) > _MAX_OUTPUT_CHARS or len(stderr) > _MAX_OUTPUT_CHARS,
    }


def _resolve_script_path(filename: str, directory: str | None) -> Path:
    clean_name = Path(str(filename or "").strip()).name
    if not clean_name or clean_name in {".", ".."} or clean_name != str(filename).strip():
        raise ValueError("filename must be a plain file name without path separators or '..'.")
    if not clean_name.endswith(".py"):
        clean_name += ".py"
    target_dir = Path(directory).expanduser().resolve() if directory else default_workspace_dir()
    target = resolve_safe_path(target_dir / clean_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def create_python_program(
    filename: str,
    code: str,
    directory: str | None = None,
    run_after: bool = False,
    args: list[str] | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """Validate Python syntax, write a script to disk, and optionally execute it."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must not be empty.")
    try:
        ast.parse(code)
    except SyntaxError as exc:
        raise ValueError(f"Python syntax error at line {exc.lineno}: {exc.msg}") from exc

    script_path = _resolve_script_path(filename, directory)
    script_path.write_text(code, encoding="utf-8")

    payload: dict[str, Any] = {
        "ok": True,
        "path": str(script_path),
        "bytes_written": script_path.stat().st_size,
        "syntax_valid": True,
    }
    if run_after:
        exec_res = run_python_file(script_path, args=args, cwd=str(script_path.parent), timeout=timeout)
        payload["execution"] = exec_res
        payload["ok"] = exec_res["ok"]
    return payload


def run_python_file(
    script_path: str | Path,
    args: list[str] | None = None,
    cwd: str | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """Execute an existing Python script with the current interpreter."""
    target = resolve_safe_path(script_path)
    if not target.is_file():
        raise FileNotFoundError(f"Python script not found: {target}")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 300:
        raise ValueError("timeout must be between 1 and 300 seconds.")
    work_dir = Path(cwd).expanduser().resolve() if cwd else target.parent
    str_args = [str(item) for item in (args or [])]
    python_exe = sys.executable
    if python_exe.lower().endswith("pythonw.exe"):
        candidate = Path(python_exe[:-11] + "python.exe")
        if candidate.is_file():
            python_exe = str(candidate)

    started = time.monotonic()
    with trusted_internal_subprocess():
        proc = subprocess.run(
            [python_exe, str(target), *str_args],
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    stdout = redact_sensitive(proc.stdout or "")
    stderr = redact_sensitive(proc.stderr or "")
    return {
        "ok": proc.returncode == 0,
        "path": str(target),
        "returncode": proc.returncode,
        "duration_ms": round((time.monotonic() - started) * 1000, 1),
        "stdout": stdout[:_MAX_OUTPUT_CHARS],
        "stderr": stderr[:_MAX_OUTPUT_CHARS],
    }
