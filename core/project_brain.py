"""Project Brain: hybrid active-workspace tracking, live Git/dev-port snapshot, and prompt projection."""
from __future__ import annotations

import json
import logging
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.guardrails import redact_sensitive, trusted_internal_subprocess

_LOG = logging.getLogger(__name__)
_PROJECT_MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", ".sln")
_DEV_PORTS = (3000, 4173, 5173, 8000, 8080)
_DEV_PROCESS_KEYWORDS = (
    "code",
    "cursor",
    "windsurf",
    "pycharm",
    "terminal",
    "powershell",
    "pwsh",
    "cmd",
    "lab",
)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class WorkspaceSnapshot:
    root: str
    name: str
    source: str
    pinned: bool
    git_branch: str = ""
    git_dirty_count: int = 0
    changed_files: tuple[str, ...] = ()
    recent_commits: tuple[str, ...] = ()
    active_dev_ports: tuple[int, ...] = ()
    recent_errors: tuple[str, ...] = ()
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "name": self.name,
            "source": self.source,
            "pinned": self.pinned,
            "git_branch": self.git_branch,
            "git_dirty_count": self.git_dirty_count,
            "changed_files": list(self.changed_files),
            "recent_commits": list(self.recent_commits),
            "active_dev_ports": list(self.active_dev_ports),
            "recent_errors": list(self.recent_errors),
            "updated_at": self.updated_at,
        }


def find_project_root(candidate: str | Path) -> Path | None:
    """Resolve the enclosing project root containing a standard project marker."""
    if not candidate:
        return None
    try:
        path = Path(candidate).expanduser().resolve()
    except OSError:
        return None
    if path.is_file():
        path = path.parent
    if not path.is_dir():
        return None
    for parent in (path, *path.parents):
        for marker in _PROJECT_MARKERS:
            if (parent / marker).exists():
                return parent
    return path


def _run_git(root: Path, *args: str) -> str | None:
    try:
        with trusted_internal_subprocess():
            proc = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=2.0,
                creationflags=_NO_WINDOW,
            )
        if proc.returncode != 0:
            return None
        return proc.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        _LOG.debug("Git probe skipped for %s: %s", root, type(exc).__name__)
        return None


def _probe_dev_ports(ports: tuple[int, ...]) -> tuple[int, ...]:
    active: list[int] = []
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.05)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                active.append(port)
    return tuple(active)


class ProjectBrain:
    """Thread-safe workspace resolver with Hybrid Auto+Pin binding and TTL snapshot cache."""

    def __init__(
        self,
        *,
        store: Any | None = None,
        ttl_seconds: float = 10.0,
        dev_ports: tuple[int, ...] = _DEV_PORTS,
    ) -> None:
        self._lock = threading.RLock()
        self._store = store
        self._ttl = max(0.5, float(ttl_seconds))
        self._dev_ports = tuple(dev_ports)
        self._pinned_root: Path | None = None
        self._recent_roots: list[Path] = []
        self._recent_errors: list[str] = []
        self._cached_snapshot: WorkspaceSnapshot | None = None
        self._cached_at: float = 0.0
        self._listeners: list[Callable[[WorkspaceSnapshot | None], None]] = []
        self._load_persisted()

    def _get_store(self) -> Any | None:
        if self._store is not None:
            return self._store
        try:
            from core.memory_store import MemoryStore

            self._store = MemoryStore()
        except Exception as exc:
            _LOG.debug("ProjectBrain MemoryStore unavailable: %s", type(exc).__name__)
            self._store = None
        return self._store

    def _load_persisted(self) -> None:
        store = self._get_store()
        if store is None:
            return
        try:
            pinned_val = store.recall("project", "pinned_workspace")
            if isinstance(pinned_val, str) and pinned_val.strip():
                candidate = Path(pinned_val).expanduser()
                if candidate.is_dir():
                    self._pinned_root = candidate.resolve()
            recent_val = store.recall("project", "recent_workspaces")
            if isinstance(recent_val, list):
                loaded: list[Path] = []
                for item in recent_val[:10]:
                    if isinstance(item, str) and Path(item).is_dir():
                        loaded.append(Path(item).resolve())
                self._recent_roots = loaded
        except Exception as exc:
            _LOG.debug("ProjectBrain failed to load persisted state: %s", type(exc).__name__)

    def _persist_state(self) -> None:
        store = self._get_store()
        if store is None:
            return
        try:
            store.remember(
                "project",
                "pinned_workspace",
                str(self._pinned_root) if self._pinned_root is not None else "",
            )
            store.remember(
                "project",
                "recent_workspaces",
                [str(p) for p in self._recent_roots[:10]],
            )
        except Exception as exc:
            _LOG.debug("ProjectBrain failed to persist state: %s", type(exc).__name__)

    def _add_recent(self, root: Path) -> None:
        resolved = root.resolve()
        self._recent_roots = [resolved, *[p for p in self._recent_roots if p != resolved]][:10]

    def add_listener(self, callback: Callable[[WorkspaceSnapshot | None], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[WorkspaceSnapshot | None], None]) -> None:
        with self._lock, suppress(ValueError):
            self._listeners.remove(callback)

    def _notify_listeners(self, snapshot: WorkspaceSnapshot | None) -> None:
        with self._lock:
            listeners = tuple(self._listeners)
        for cb in listeners:
            try:
                cb(snapshot)
            except Exception as exc:
                _LOG.debug("ProjectBrain listener error: %s", type(exc).__name__)

    @property
    def pinned_root(self) -> Path | None:
        with self._lock:
            if self._pinned_root is not None and self._pinned_root.is_dir():
                return self._pinned_root
            return None

    def recent_workspaces(self) -> list[str]:
        with self._lock:
            return [str(p) for p in self._recent_roots if p.is_dir()]

    def pin(self, path: str | Path) -> WorkspaceSnapshot:
        resolved = find_project_root(path)
        if resolved is None or not resolved.is_dir():
            raise ValueError(f"Workspace path does not exist: {path}")
        with self._lock:
            self._pinned_root = resolved
            self._add_recent(resolved)
            self._cached_snapshot = None
            self._cached_at = 0.0
            self._persist_state()
        snap = self.get_snapshot(force_refresh=True, probe_ports=False)
        assert snap is not None
        self._notify_listeners(snap)
        return snap

    def unpin(self) -> None:
        with self._lock:
            self._pinned_root = None
            self._cached_snapshot = None
            self._cached_at = 0.0
            self._persist_state()
        self._notify_listeners(None)

    def record_error(self, summary: str) -> None:
        clean = str(redact_sensitive(str(summary or "").strip())).replace("\n", " ")[:240]
        if not clean:
            return
        with self._lock:
            self._recent_errors = [clean, *self._recent_errors][:5]
            self._cached_at = 0.0

    def resolve_active_workspace(
        self,
        *,
        window_title: str = "",
        process_name: str = "",
        lab_ide_root: str | Path | None = None,
    ) -> tuple[Path | None, str]:
        with self._lock:
            if self._pinned_root is not None and self._pinned_root.is_dir():
                return self._pinned_root, "pinned"
            recent = list(self._recent_roots)

        if lab_ide_root:
            found = find_project_root(lab_ide_root)
            if found is not None:
                return found, "auto"

        proc_lower = (process_name or "").casefold()
        title_lower = (window_title or "").casefold()
        if title_lower and (not proc_lower or any(k in proc_lower for k in _DEV_PROCESS_KEYWORDS)):
            for candidate in recent:
                if candidate.name.casefold() in title_lower and candidate.is_dir():
                    return candidate, "auto"
        return None, "auto"

    def _collect_snapshot(
        self, root: Path, source: str, *, probe_ports: bool
    ) -> WorkspaceSnapshot:
        branch = ""
        changed: list[str] = []
        status_out = _run_git(root, "status", "--porcelain", "-b")
        if status_out is not None:
            for line in status_out.splitlines():
                if line.startswith("## "):
                    raw_branch = line[3:].strip()
                    branch = raw_branch.split("...", 1)[0].strip()
                elif line.strip():
                    changed.append(line[3:].strip()[:120])

        commits: list[str] = []
        if status_out is not None:
            log_out = _run_git(root, "log", "-n", "3", "--oneline")
            if log_out:
                commits = [
                    str(redact_sensitive(ln.strip()))[:100]
                    for ln in log_out.splitlines()
                    if ln.strip()
                ]

        ports = _probe_dev_ports(self._dev_ports) if probe_ports else ()
        with self._lock:
            errors = tuple(self._recent_errors)
            self._add_recent(root)
        return WorkspaceSnapshot(
            root=str(root),
            name=root.name,
            source=source,
            pinned=(source == "pinned"),
            git_branch=branch,
            git_dirty_count=len(changed),
            changed_files=tuple(changed[:12]),
            recent_commits=tuple(commits[:3]),
            active_dev_ports=ports,
            recent_errors=errors,
            updated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )

    def get_snapshot(
        self,
        *,
        force_refresh: bool = False,
        window_title: str = "",
        process_name: str = "",
        lab_ide_root: str | Path | None = None,
        probe_ports: bool = True,
    ) -> WorkspaceSnapshot | None:
        root, source = self.resolve_active_workspace(
            window_title=window_title,
            process_name=process_name,
            lab_ide_root=lab_ide_root,
        )
        if root is None:
            return None
        now = time.monotonic()
        with self._lock:
            cached = self._cached_snapshot
            if (
                not force_refresh
                and cached is not None
                and cached.root == str(root)
                and cached.source == source
                and (now - self._cached_at) < self._ttl
            ):
                return cached
        snap = self._collect_snapshot(root, source, probe_ports=probe_ports)
        with self._lock:
            self._cached_snapshot = snap
            self._cached_at = time.monotonic()
        return snap

    def format_prompt_context(self) -> str:
        snap = self.get_snapshot(probe_ports=False)
        if snap is None:
            return ""
        tag = "PIN" if snap.pinned else "AUTO"
        parts = [f"Progetto attivo [{tag}]: {json.dumps(snap.name, ensure_ascii=False)}"]
        if snap.git_branch:
            parts.append(f"branch={snap.git_branch}")
        if snap.git_dirty_count:
            parts.append(f"modificati={snap.git_dirty_count}")
        if snap.active_dev_ports:
            parts.append("porte=" + ",".join(str(p) for p in snap.active_dev_ports))
        if snap.recent_errors:
            parts.append(f"ultimo_errore={snap.recent_errors[0][:90]}")
        summary = " | ".join(parts)
        return str(redact_sensitive(summary))[:600]


_brain: ProjectBrain | None = None
_brain_lock = threading.Lock()


def get_project_brain() -> ProjectBrain:
    global _brain
    with _brain_lock:
        if _brain is None:
            _brain = ProjectBrain()
        return _brain


def reset_project_brain() -> None:
    global _brain
    with _brain_lock:
        _brain = None
