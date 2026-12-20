"""Confined file-system tool: create folders and files only inside allowed roots.

Safety model (deny-by-default):
- every path is resolved with realpath (so symlinks/``..`` cannot escape) and
  must live under one of ``allowed_roots`` (default: ``workspace/`` in the repo);
- path components matching ``blocked_patterns`` (.env, .git, keys, ...) are refused;
- file size and files-per-call are capped;
- there is NO delete action, and overwrites are explicit and audited.

Overrides live in config/fs_sandbox.json (git-ignored). Config can add roots,
add blocked patterns and tune limits; it can never remove the default patterns.
"""

from __future__ import annotations

import base64
import binascii
import fnmatch
import json
import os
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

from core.paths import get_writable_path

BASE_DIR = get_writable_path()
CONFIG_PATH = BASE_DIR / "config" / "fs_sandbox.json"
DEFAULT_ROOT = BASE_DIR / "workspace"
MISC_DIR = "Projects/Misc"  # catch-all for files written straight into the workspace root
DEFAULT_ALLOWED_ROOTS: tuple[Path, ...] = (DEFAULT_ROOT,)
DEFAULT_BLOCKED_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    ".git",
    ".gitmodules",
    "node_modules",
    "id_rsa*",
    "id_ed25519*",
    "*.pem",
    "*.key",
    ".audit",  # the audit trail must not be writable through this tool
    ".plan",  # supervisor state: plans, artifacts and reports are internal
    ".artifacts",
    ".reports",
    ".tmp",  # per-task partial outputs of parallel swarm runs
    ".screen",  # desktop screenshots are private to the Gemini Live session
    ".memory",  # vector index of the long-term memory (plugins.memory_rag)
)
DEFAULT_MAX_FILE_SIZE_MB = 2.0
DEFAULT_MAX_FILES_PER_CALL = 200
_DEFAULT_READ_BYTES = 65_536

PLUGIN = {
    "name": "fs_sandbox",
    "description": (
        "Create folders and text files safely inside the confined workspace "
        "(workspace/ by default). Actions: mkdir, write_file, append_file, "
        "list_dir, read_file, move, copy. There is no delete. Paths outside the "
        "allowed roots are refused. Files written directly in the workspace root "
        "go to Projects/Misc/. Use this to create project files; do NOT use "
        "file_controller for generated project code."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "mkdir | write_file | append_file | list_dir | read_file | move | copy",
            },
            "path": {"type": "STRING", "description": "Target path (relative = inside workspace/)"},
            "content": {"type": "STRING", "description": "Text (or base64 data when encoding='base64') for write_file/append_file"},
            "encoding": {"type": "STRING", "description": "'utf-8' (default) or 'base64' to write binary files such as screenshots"},
            "overwrite": {"type": "BOOLEAN", "description": "Allow replacing an existing file (default false)"},
            "src": {"type": "STRING", "description": "Source path for move/copy"},
            "dst": {"type": "STRING", "description": "Destination path for move/copy"},
            "max_bytes": {"type": "INTEGER", "description": "Max bytes to read for read_file"},
        },
        "required": ["action"],
    },
}

_audit_lock = threading.Lock()


class FsSandboxError(Exception):
    """A request was refused by the sandbox policy."""


def _load_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


class FsSandbox:
    def __init__(
        self,
        allowed_roots=None,
        blocked_patterns=None,
        max_file_size_mb: float | None = None,
        max_files_per_call: int | None = None,
        config_path: Path | None = None,
    ) -> None:
        cfg = _load_config(config_path if config_path is not None else CONFIG_PATH)
        roots = allowed_roots if allowed_roots is not None else cfg.get("allowed_roots")
        if not isinstance(roots, (list, tuple)) or not roots:
            roots = DEFAULT_ALLOWED_ROOTS
        resolved = []
        for root in roots:
            candidate = Path(str(root))
            if not candidate.is_absolute():
                candidate = BASE_DIR / candidate
            resolved.append(os.path.realpath(candidate))
        self.roots: tuple[str, ...] = tuple(resolved)

        extra = blocked_patterns if blocked_patterns is not None else cfg.get("blocked_patterns")
        extra = [p for p in extra if isinstance(p, str)] if isinstance(extra, (list, tuple)) else []
        self.blocked: tuple[str, ...] = tuple(dict.fromkeys((*DEFAULT_BLOCKED_PATTERNS, *extra)))

        size_mb = max_file_size_mb if max_file_size_mb is not None else cfg.get("max_file_size_mb")
        self.max_file_bytes = int(
            (size_mb if isinstance(size_mb, (int, float)) and size_mb > 0 else DEFAULT_MAX_FILE_SIZE_MB)
            * 1024
            * 1024
        )
        files = max_files_per_call if max_files_per_call is not None else cfg.get("max_files_per_call")
        self.max_files = files if isinstance(files, int) and files > 0 else DEFAULT_MAX_FILES_PER_CALL
        self.audit_path = Path(self.roots[0]) / ".audit" / "fs.log"

    # -- policy ---------------------------------------------------------
    def _resolve(self, raw: str) -> str:
        if not isinstance(raw, str) or not raw.strip():
            raise FsSandboxError("path is required")
        if "\x00" in raw:
            raise FsSandboxError("invalid path")
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = Path(self.roots[0]) / candidate
        real = os.path.realpath(candidate)
        norm = os.path.normcase(real)
        for root in self.roots:
            root_norm = os.path.normcase(root)
            if norm == root_norm or norm.startswith(root_norm + os.sep):
                self._check_blocked(real, root)
                return real
        raise FsSandboxError("path is outside the allowed roots")

    def _check_blocked(self, real: str, root: str) -> None:
        relative = os.path.relpath(real, root)
        parts = [] if relative == "." else relative.split(os.sep)
        for part in parts:
            for pattern in self.blocked:
                if fnmatch.fnmatch(part.lower(), pattern.lower()):
                    raise FsSandboxError(f"path component '{part}' matches blocked pattern '{pattern}'")

    def _check_size(self, size: int) -> None:
        if size > self.max_file_bytes:
            raise FsSandboxError(f"file would exceed the {self.max_file_bytes} byte limit")

    # -- audit ----------------------------------------------------------
    def _audit(self, action: str, path: str, ok: bool, **extra) -> None:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "path": path,
            "ok": ok,
            **extra,
        }
        try:
            with _audit_lock:
                self.audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self.audit_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            # An unwritable audit trail must stop mutations, never pass silently.
            raise FsSandboxError("audit log is not writable; refusing to proceed") from None

    # -- actions --------------------------------------------------------
    def execute(self, action: str, **params) -> dict:
        """Run one action. Always returns {ok, action, paths, bytes, error, ...}."""
        action = str(action or "").strip().lower()
        result = {"ok": False, "action": action, "paths": [], "bytes": 0, "error": None}
        handler = getattr(self, f"_do_{action}", None) if action in _ACTIONS else None
        if handler is None:
            result["error"] = f"unknown action '{action}'; supported: {', '.join(_ACTIONS)}"
            return result
        try:
            result.update(handler(**params))
            result["ok"] = True
        except FsSandboxError as exc:
            result["error"] = str(exc)
            self._try_audit_denial(action, params, str(exc))
        except TypeError as exc:
            result["error"] = f"invalid parameters: {exc}"
        except OSError as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
            self._try_audit_denial(action, params, result["error"])
        return result

    def _try_audit_denial(self, action: str, params: dict, error: str) -> None:
        if action in _READ_ONLY:
            return
        target = params.get("path") or params.get("dst") or params.get("src") or ""
        try:
            self._audit(action, str(target), False, error=error)
        except FsSandboxError:
            pass

    def _do_mkdir(self, path: str) -> dict:
        real = self._resolve(path)
        existed = os.path.isdir(real)
        os.makedirs(real, exist_ok=True)
        self._audit("mkdir", real, True, existed=existed)
        return {"paths": [real]}

    def redirect_root_file(self, raw: str) -> str:
        """A file aimed straight at the workspace root is filed under Projects/Misc/ instead."""
        real = self._resolve(raw)
        root = self.roots[0]
        if os.path.normcase(os.path.dirname(real)) == os.path.normcase(root) and not os.path.isdir(real):
            return os.path.join(root, *MISC_DIR.split("/"), os.path.basename(real))
        return raw

    def _write(self, path: str, content: str, mode: str, overwrite: bool, encoding: str = "utf-8") -> dict:
        if not isinstance(content, str):
            raise FsSandboxError("content must be a string")
        requested = path
        path = self.redirect_root_file(path)
        real = self._resolve(path)
        if encoding == "base64":
            try:
                data = base64.b64decode(content, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise FsSandboxError(f"content is not valid base64: {exc}") from exc
        elif encoding == "utf-8":
            data = content.encode("utf-8")
        else:
            raise FsSandboxError("encoding must be 'utf-8' or 'base64'")
        exists = os.path.exists(real)
        if exists and os.path.isdir(real):
            raise FsSandboxError("path is a directory")
        before = os.path.getsize(real) if exists else 0
        if mode == "w" and exists and not overwrite:
            raise FsSandboxError("file exists; pass overwrite=true to replace it")
        after = len(data) if mode == "w" else before + len(data)
        self._check_size(after)
        os.makedirs(os.path.dirname(real), exist_ok=True)
        self._audit(
            "write_file" if mode == "w" else "append_file",
            real,
            True,
            overwrite=bool(exists and mode == "w"),
            size_before=before,
            size_after=after,
            **({"redirected_from": str(requested)} if path != requested else {}),
        )
        with open(real, "wb" if mode == "w" else "ab") as handle:
            handle.write(data)
        return {"paths": [real], "bytes": len(data), **({"redirected_from": str(requested)} if path != requested else {})}

    def _do_write_file(self, path: str, content: str = "", overwrite: bool = False, encoding: str = "utf-8") -> dict:
        return self._write(path, content, "w", bool(overwrite), encoding)

    def _do_append_file(self, path: str, content: str = "", encoding: str = "utf-8") -> dict:
        return self._write(path, content, "a", False, encoding)

    def _do_list_dir(self, path: str = ".") -> dict:
        real = self._resolve(path)
        if not os.path.isdir(real):
            raise FsSandboxError("path is not a directory")
        entries = []
        with os.scandir(real) as scan:
            for entry in sorted(scan, key=lambda e: e.name.lower()):
                if len(entries) >= self.max_files:
                    break
                entries.append(
                    {"name": entry.name, "type": "dir" if entry.is_dir(follow_symlinks=False) else "file"}
                )
        return {"paths": [real], "entries": entries}

    def _do_read_file(self, path: str, max_bytes: int = _DEFAULT_READ_BYTES) -> dict:
        real = self._resolve(path)
        if not os.path.isfile(real):
            raise FsSandboxError("path is not a file")
        limit = max(1, min(int(max_bytes), self.max_file_bytes))
        with open(real, "rb") as handle:
            data = handle.read(limit + 1)
        return {
            "paths": [real],
            "bytes": min(len(data), limit),
            "content": data[:limit].decode("utf-8", errors="replace"),
            "truncated": len(data) > limit,
        }

    def _transfer_targets(self, src: str, dst: str, overwrite: bool) -> tuple[str, str]:
        real_src, real_dst = self._resolve(src), self._resolve(dst)
        if not os.path.exists(real_src):
            raise FsSandboxError("source does not exist")
        if os.path.normcase(real_src) in {os.path.normcase(r) for r in self.roots}:
            raise FsSandboxError("an allowed root itself cannot be moved or copied")
        if os.path.normcase(real_dst).startswith(os.path.normcase(real_src) + os.sep):
            raise FsSandboxError("destination is inside the source")
        if os.path.exists(real_dst):
            if os.path.isdir(real_dst) or os.path.isdir(real_src) or not overwrite:
                raise FsSandboxError("destination exists; only files can be replaced with overwrite=true")
        return real_src, real_dst

    def _do_copy(self, src: str, dst: str, overwrite: bool = False) -> dict:
        real_src, real_dst = self._transfer_targets(src, dst, bool(overwrite))
        copied: list[str] = []
        total = 0
        replacing = os.path.exists(real_dst)
        os.makedirs(os.path.dirname(real_dst), exist_ok=True)
        if os.path.isfile(real_src):
            self._check_size(os.path.getsize(real_src))
            copied.append(real_dst)
            total = os.path.getsize(real_src)
            self._audit("copy", real_dst, True, src=real_src, overwrite=replacing, size_after=total)
            shutil.copyfile(real_src, real_dst)
            return {"paths": copied, "bytes": total}

        plan: list[tuple[str, str]] = []
        for current, dirs, files in os.walk(real_src, followlinks=False):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current, d)) and not self._is_blocked_name(d)]
            for name in files:
                source_file = os.path.join(current, name)
                if os.path.islink(source_file) or self._is_blocked_name(name):
                    continue
                if len(plan) >= self.max_files:
                    raise FsSandboxError(f"more than {self.max_files} files in one call")
                size = os.path.getsize(source_file)
                self._check_size(size)
                total += size
                plan.append((source_file, os.path.join(real_dst, os.path.relpath(source_file, real_src))))
        self._audit("copy", real_dst, True, src=real_src, files=len(plan), size_after=total)
        os.makedirs(real_dst, exist_ok=True)
        for source_file, target_file in plan:
            os.makedirs(os.path.dirname(target_file), exist_ok=True)
            shutil.copyfile(source_file, target_file)
            copied.append(target_file)
        return {"paths": copied or [real_dst], "bytes": total}

    def _is_blocked_name(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in self.blocked)

    def _do_move(self, src: str, dst: str, overwrite: bool = False) -> dict:
        real_src, real_dst = self._transfer_targets(src, dst, bool(overwrite))
        replacing = os.path.exists(real_dst)
        size = os.path.getsize(real_src) if os.path.isfile(real_src) else 0
        os.makedirs(os.path.dirname(real_dst), exist_ok=True)
        self._audit("move", real_dst, True, src=real_src, overwrite=replacing, size_after=size)
        os.replace(real_src, real_dst)
        return {"paths": [real_dst], "bytes": size}


_ACTIONS = ("mkdir", "write_file", "append_file", "list_dir", "read_file", "move", "copy")
_READ_ONLY = {"list_dir", "read_file"}


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Plugin entry point: returns the structured result as a JSON string."""
    params = dict(parameters or {})
    action = params.pop("action", "")
    allowed = {"path", "content", "overwrite", "src", "dst", "max_bytes", "encoding"}
    unknown = set(params) - allowed
    if unknown:
        return json.dumps(
            {"ok": False, "action": str(action), "paths": [], "bytes": 0, "error": f"unknown parameters: {sorted(unknown)}"}
        )
    try:
        result = FsSandbox().execute(action, **{k: v for k, v in params.items() if v is not None})
    except Exception as exc:  # noqa: BLE001 - surface as structured error, never silent
        result = {"ok": False, "action": str(action), "paths": [], "bytes": 0, "error": f"{type(exc).__name__}: {exc}"}
    return json.dumps(result, ensure_ascii=False)
