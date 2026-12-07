"""3-tier Workspace Trust policy and 1-click Undo snapshot helpers for Project Brain."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.undo import push_undo

_MAX_UNDO_SNAPSHOT_BYTES = 2 * 1024 * 1024

_READ_ONLY_TOOLS = frozenset({"workspace_reader", "view_file", "list_dir", "search_code"})
_READ_ONLY_TERMINAL_ACTIONS = frozenset({"find_files", "find_executable", "system_info"})
_READ_ONLY_COMMAND_PREFIXES = (
    "git status",
    "git diff",
    "git log",
    "pytest",
    "python -m pytest",
    "ruff check",
    "python -m ruff check",
)
_DESTRUCTIVE_TOOLS = frozenset(
    {"kill_process", "restart_process", "delete_note", "shutdown", "restart"}
)
_WRITE_TOOLS = frozenset(
    {
        "terminal_assistant",
        "code_helper",
        "dev_agent",
        "coder_agent",
        "file_processor",
        "vscode_agent",
        "vscode_control",
    }
)
_SENSITIVE_NAME_RE = re.compile(
    r"(?:^|[\\/])(?:\.env(?:\.[^\\/]+)?|secrets\.json|api_keys\.json|\.ssh|id_rsa|id_ed25519)$"
    r"|\.(?:pem|key)$",
    re.IGNORECASE,
)
_DESTRUCTIVE_CMD_RE = re.compile(
    r"\b(?:rm\s+-rf|del\s+/[fq]|rmdir\s+/s|format\s+|shutdown|taskkill|git\s+push\s+--force)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TrustDecision:
    tier: int  # 1=silent, 2=preview_undo, 3=strict_confirm
    mode: str
    reason: str
    in_pinned_workspace: bool


def _is_sensitive_target(target_str: str) -> bool:
    clean = str(target_str or "").strip()
    if not clean:
        return False
    norm = clean.replace("\\", "/")
    if "/.git/" in norm or norm.endswith("/.git") or norm.endswith("/.git/config"):
        return True
    return bool(_SENSITIVE_NAME_RE.search(clean))


def _resolve_candidate_path(parameters: dict[str, Any], pinned_root: Path | None) -> Path | None:
    for key in ("path", "file_path", "target", "filename", "cwd", "workspace"):
        raw = parameters.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        p = Path(raw.strip()).expanduser()
        if not p.is_absolute() and pinned_root is not None:
            p = pinned_root / p
        try:
            return p.resolve()
        except OSError:
            return None
    return None


def _is_within_root(path: Path | None, root: Path | None) -> bool:
    if path is None or root is None:
        return False
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


def classify_workspace_action(
    tool_name: str,
    parameters: dict[str, Any] | None,
    pinned_root: Path | None,
) -> TrustDecision:
    """Classify an action into Tier 1 (silent), Tier 2 (preview+undo), or Tier 3 (strict confirm)."""
    params = parameters or {}
    name = str(tool_name or "").strip()
    action = str(params.get("action") or params.get("mode") or "").strip().casefold()

    target_path = _resolve_candidate_path(params, pinned_root)
    in_pinned = _is_within_root(target_path, pinned_root)

    for key in ("path", "file_path", "target", "filename", "command"):
        val = params.get(key)
        if isinstance(val, str) and _is_sensitive_target(val):
            return TrustDecision(3, "strict_confirm", "sensitive_path_protected", in_pinned)

    cmd = str(params.get("command") or "").strip()
    if name in _DESTRUCTIVE_TOOLS or (cmd and _DESTRUCTIVE_CMD_RE.search(cmd)):
        return TrustDecision(3, "strict_confirm", "destructive_operation", in_pinned)

    if name == "project_brain":
        if action in {"status", "refresh", "list_recent"}:
            return TrustDecision(1, "silent", "project_brain_readonly", in_pinned)
        return TrustDecision(2, "preview_undo", "project_brain_state_change", True)

    if name in _READ_ONLY_TOOLS:
        if target_path is None or in_pinned:
            return TrustDecision(1, "silent", "readonly_tool", in_pinned)
        return TrustDecision(3, "strict_confirm", "outside_pinned_workspace", False)

    if name == "terminal_assistant" and action in _READ_ONLY_TERMINAL_ACTIONS:
        return TrustDecision(1, "silent", "readonly_terminal_assistant", in_pinned)

    if name in {"terminal_run", "terminal_exec"} and cmd:
        cmd_lower = " ".join(cmd.casefold().split())
        if (
            any(cmd_lower == p or cmd_lower.startswith(p + " ") for p in _READ_ONLY_COMMAND_PREFIXES)
            and (target_path is None or in_pinned)
        ):
            return TrustDecision(1, "silent", "readonly_dev_command", in_pinned)

    if pinned_root is not None and in_pinned and (name in _WRITE_TOOLS or action.startswith("create")):
        return TrustDecision(2, "preview_undo", "write_inside_pinned_workspace", True)

    return TrustDecision(3, "strict_confirm", "default_strict_boundary", in_pinned)


def snapshot_file_for_undo(path: str | Path, label: str | None = None) -> bool:
    """Capture a file's pre-edit state and push a 1-click rollback handler onto core.undo."""
    target = Path(path).expanduser().resolve()
    existed = target.is_file()
    prior_bytes: bytes | None = None
    if existed:
        try:
            if target.stat().st_size > _MAX_UNDO_SNAPSHOT_BYTES:
                return False
            prior_bytes = target.read_bytes()
        except OSError:
            return False

    desc = label or f"Ripristina {target.name}"

    def _rollback() -> str:
        if existed and prior_bytes is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".undo_tmp")
            try:
                tmp.write_bytes(prior_bytes)
                os.replace(tmp, target)
            finally:
                if tmp.exists():
                    tmp.unlink(missing_ok=True)
            return f"Ripristinato {target.name} allo stato precedente."
        if target.exists():
            target.unlink()
            return f"Rimosso file creato {target.name}."
        return f"Nessuna modifica residua su {target.name}."

    push_undo(desc, _rollback)
    return True
