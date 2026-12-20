"""Isolated virtualenv (``venv_auto_generated/``) for the optional dependencies of auto-generated plugins.

Only vetted packages (see ``core.plugin_guard.OPTIONAL_DEPENDENCIES``) are ever installed. The subprocess runner is
injectable so tests never touch pip or the network.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from core.plugin_guard import ALTERNATIVES, OPTIONAL_DEPENDENCIES

log = logging.getLogger(__name__)

VENV_DIRNAME = "venv_auto_generated"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
INSTALL_TIMEOUT_SEC = 180.0
# Exact versions only: an unpinned install would pull whatever is newest on the index (supply-chain risk).
PINNED_VERSIONS = {"beautifulsoup4": "4.15.0", "soupsieve": "4.0"}

Runner = Callable[[list[str], float], "subprocess.CompletedProcess"]


def _pinned_requirements(package: str) -> list[str]:
    """``package`` plus its known transitive dependencies, each at an exact version."""
    names = [package]
    if package == "beautifulsoup4":
        names.append("soupsieve")
    return [f"{name}=={PINNED_VERSIONS[name]}" if name in PINNED_VERSIONS else name for name in names]


@dataclass
class DepsResult:
    ok: bool
    installed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    error: str = ""


def venv_dir(root: Path | None = None) -> Path:
    return Path(root or PROJECT_ROOT) / VENV_DIRNAME


def venv_python(root: Path | None = None) -> Path | None:
    base = venv_dir(root)
    for candidate in (base / "Scripts" / "python.exe", base / "bin" / "python"):
        if candidate.is_file():
            return candidate
    return None


def _default_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    from core.guardrails import trusted_internal_subprocess

    with trusted_internal_subprocess():
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def _import_name(package: str) -> str:
    return OPTIONAL_DEPENDENCIES.get(package, (package,))[0]


def is_installed(package: str, root: Path | None = None, runner: Runner | None = None) -> bool:
    py = venv_python(root)
    if py is None:
        return False
    try:
        proc = (runner or _default_runner)([str(py), "-c", f"import {_import_name(package)}"], 30.0)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def alternative_for(package: str) -> str:
    return ALTERNATIVES.get(package, f"the standard library instead of {package}")


def ensure_dependencies(packages: Iterable[str], *, root: Path | None = None, runner: Runner | None = None) -> DepsResult:
    """Make ``packages`` importable from the isolated venv, creating it on first use."""
    run = runner or _default_runner
    wanted = [p for p in dict.fromkeys(packages) if p]
    if not wanted:
        return DepsResult(True)
    unknown = [p for p in wanted if p not in OPTIONAL_DEPENDENCIES]
    if unknown:
        return DepsResult(False, failed=unknown, alternatives=[alternative_for(p) for p in unknown],
                          error=f"package(s) not allowed: {', '.join(unknown)}")
    try:
        if venv_python(root) is None:
            created = run([sys.executable, "-m", "venv", str(venv_dir(root))], INSTALL_TIMEOUT_SEC)
            if created.returncode != 0:
                raise RuntimeError((created.stderr or created.stdout or "venv creation failed").strip()[-300:])
        py = venv_python(root)
        if py is None and runner is not None:  # a mocked runner creates nothing on disk
            py = venv_dir(root) / "Scripts" / "python.exe"
        if py is None:
            raise RuntimeError("virtualenv python not found after creation")
        result = DepsResult(True)
        for package in wanted:
            if is_installed(package, root, runner):
                result.installed.append(package)
                continue
            proc = run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                        "--only-binary=:all:", *_pinned_requirements(package)],
                       INSTALL_TIMEOUT_SEC)
            if proc.returncode == 0:
                result.installed.append(package)
            else:
                result.ok = False
                result.failed.append(package)
                result.alternatives.append(alternative_for(package))
                result.error = (proc.stderr or proc.stdout or "pip install failed").strip()[-300:]
        return result
    except Exception as exc:  # noqa: BLE001 - timeout, no network, no disk: report instead of raising
        log.warning("dependency install failed: %s", exc)
        return DepsResult(False, failed=wanted, alternatives=[alternative_for(p) for p in wanted],
                          error=f"{type(exc).__name__}: {exc}"[:300])
