"""Central security policy for command, path, plugin, and memory guards."""
from __future__ import annotations

import json
import ntpath
import os
import re
import subprocess
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
_PROJECT_POLICY_PATH = BASE_DIR / "regole e vincoli" / "regole e vincoli.md"
_USER_CANONICAL_POLICY = (
    Path.home() / "Downloads" / "Mark-LII-main" / "Mark-LII-main"
    / "regole e vincoli" / "regole e vincoli.md"
)


def _select_policy_path(configured: str, canonical: Path, project: Path) -> Path:
    if configured.strip():
        return Path(configured.strip()).expanduser().resolve()
    return canonical if canonical.is_file() or canonical.parent.parent.is_dir() else project


POLICY_PATH = _select_policy_path(
    os.environ.get("JARVIS_POLICY_PATH", ""), _USER_CANONICAL_POLICY, _PROJECT_POLICY_PATH
)

_BLOCKED_COMMAND = re.compile(
    r"(?:\brm\b|\bdel\b|\berase\b|\brmdir\b|\brd\b|"
    r"\bshutdown(?:\.exe)?\b|\btaskkill(?:\.exe)?\b|"
    r"\bformat(?:\.com)?\b|\breg(?:\.exe)?\s+delete\b|"
    r"\bsudo\b|\bchmod\b|\bcurl\s*\|\s*bash\b|"
    r"\binvoke-webrequest\b|\bremove-item\b|\bformat[- ]volume\b|\bdiskpart\b)",
    re.IGNORECASE,
)
_SHELL_METACHARACTERS = re.compile(r"(?:\||&&|[<>;`]|\$\()")
_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|password|passwd|secret|token|authorization)(\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\b(?:sk|ghp|xox[baprs])-?[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    # Extended set (P4): JWT, AWS access keys, Bearer tokens, GitHub fine-grained PATs.
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"),  # JWT
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),                                       # AWS access key id
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}\b"),                            # Bearer token
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),                                    # GitHub fine-grained PAT
)
_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_CARD_IIN_RE = re.compile(r"^(?:4|5[1-5]|2(?:2[2-9]|[3-6]\d|7[01]|720)|3[47]|6(?:011|5))")
_ALLOWED_USER_EXECUTABLES = {
    "brightnessctl", "ffmpeg", "ffprobe", "ollama", "open",
    "pactl",
    "steam", "steam.exe", "tasklist", "wmctrl",
    "which", "xrandr", "pgrep", "xdg-open", "gtk-launch", "notepad.exe",
    "code", "xset",
    "networksetup", "pmset", "msg",
    "git", "git.exe", "gh", "gh.exe", "pytest", "pytest.exe",
}

# Shells, admin utilities, and language runtimes are available only to trusted internal actions.
_INTERNAL_EXECUTABLES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "magnify.exe", "cmd", "cmd.exe", "powershell", "powershell.exe", "cua-driver.exe",
    "python", "python.exe", "python3", "python3.exe", "pip", "pip.exe",
    "node", "node.exe", "npm", "npm.cmd", "npx", "npx.cmd", "code.cmd",
    "crontab", "osascript", "netsh", "arp", "arp.exe", "ipconfig", "ipconfig.exe",
    "systemctl", "launchctl",
}
_SAFE_GIT_SUBCOMMANDS = frozenset({
    "status", "log", "diff", "branch", "rev-parse", "show", "ls-files", "--version", "-v",
})
_BLOCKED_GIT_FLAGS = ("-c", "--config-env", "--exec-path", "--git-dir", "--work-tree", "--upload-pack")
_BLOCKED_PYTEST_FLAGS = ("-o", "--override-ini", "-c", "--rootdir", "-p", "--pyargs", "--confcutdir")
_INTERNAL_SUBPROCESS_STATE = threading.local()


@contextmanager
def trusted_internal_subprocess() -> Iterator[None]:
    """Grant trusted internal subprocess permission on the current thread."""
    prev = getattr(_INTERNAL_SUBPROCESS_STATE, "depth", 0)
    _INTERNAL_SUBPROCESS_STATE.depth = prev + 1
    try:
        yield
    finally:
        _INTERNAL_SUBPROCESS_STATE.depth = prev


def is_trusted_internal() -> bool:
    return getattr(_INTERNAL_SUBPROCESS_STATE, "depth", 0) > 0


_SAFE_GH_SUBCOMMANDS = frozenset({
    "copilot", "status", "issue", "pr", "repo", "run", "workflow",
    "release", "auth", "search", "--version", "-v",
})
_BLOCKED_GH_SUBCOMMANDS = frozenset({
    "api", "extension", "alias", "ssh-key", "gpg-key", "secret",
    "variable", "codespace", "gist",
})


def _validate_user_dev_args(executable: str, args: Sequence[str]) -> None:
    if executable in {"git", "git.exe"}:
        for arg in args:
            low = arg.casefold()
            if any(low == flag or low.startswith(flag + "=") for flag in _BLOCKED_GIT_FLAGS):
                raise PermissionError(f"Blocked: git flag '{arg}' is not permitted.")
        first_cmd = next((a for a in args if a in {"--version", "-v"} or not a.startswith("-")), "")
        if first_cmd not in _SAFE_GIT_SUBCOMMANDS:
            raise PermissionError(f"Blocked: git subcommand '{first_cmd}' is not permitted.")
    elif executable in {"gh", "gh.exe"}:
        first_cmd = next((a for a in args if a in {"--version", "-v"} or not a.startswith("-")), "")
        if first_cmd in _BLOCKED_GH_SUBCOMMANDS or first_cmd not in _SAFE_GH_SUBCOMMANDS:
            raise PermissionError(f"Blocked: gh subcommand '{first_cmd}' is not permitted.")
    elif executable in {"pytest", "pytest.exe"}:
        for arg in args:
            low = arg.casefold()
            if any(low == flag or low.startswith(flag + "=") for flag in _BLOCKED_PYTEST_FLAGS):
                raise PermissionError(f"Blocked: pytest flag '{arg}' is not permitted.")
            if ".." in Path(arg).parts:
                raise PermissionError("Blocked: pytest path traversal is not permitted.")


def _sandbox_docker_command(command: Sequence[object] | str) -> bool:
    if not isinstance(command, (list, tuple)):
        return False
    args = [str(part) for part in command[1:]]
    name = r"jarvis-sandbox-[0-9a-f]{32}"
    if len(args) == 18 and args[:2] == ["create", "--name"]:
        return (
            re.fullmatch(name, args[2]) is not None
            and args[3:-4] == [
                "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=32",
                "--memory=256m", "--cpus=0.5", "--user=65534:65534",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=16m", "-i",
            ]
            and re.fullmatch(r"[a-z0-9][a-z0-9._/:@-]*", args[-4]) is not None
            and args[-3:] == ["python", "-I", "-"]
        )
    return (
        len(args) == 3 and args[:2] == ["image", "inspect"]
        and re.fullmatch(r"[a-z0-9][a-z0-9._/:@-]*", args[2]) is not None
    ) or (
        len(args) == 4 and args[:3] == ["start", "-a", "-i"]
        and re.fullmatch(name, args[3]) is not None
    ) or (
        len(args) == 3 and args[:2] == ["rm", "-f"]
        and re.fullmatch(name, args[2]) is not None
    )


def _is_launcher_game_executable(command: Sequence[object]) -> bool:
    """Allow only executables inside conventional Steam/Epic game libraries."""
    if not command:
        return False
    raw = Path(str(command[0]))
    if not raw.is_absolute() or raw.suffix.lower() != ".exe":
        return False
    try:
        path = raw.resolve()
        parts = {part.casefold() for part in path.parts}
        return (
            ("steamapps" in parts and "common" in parts)
            or (
                ("program files" in parts or "program files (x86)" in parts)
                and "epic games" in parts
            )
        )
    except OSError:
        return False

def require_policy_file() -> str:
    """Load the user policy before any assistant work starts."""
    if not POLICY_PATH.is_file():
        raise RuntimeError(f"Security policy missing: {POLICY_PATH}")
    return POLICY_PATH.read_text(encoding="utf-8")


def append_rule(rule: str, *, confirmed: bool = False) -> None:
    """Persist a newly supplied rule in the canonical policy file when confirmed."""
    if not confirmed:
        raise PermissionError("Blocked: updating security policy rules requires explicit confirmation")
    text = require_policy_file()
    normalized = rule.strip()
    if normalized and normalized not in text:
        with POLICY_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"\n- {normalized}\n")


def _command_text(command: Sequence[object] | str) -> str:
    if isinstance(command, str):
        return command
    return " ".join(str(part) for part in command)


def validate_command(
    command: Sequence[object] | str,
    *,
    shell: bool = False,
    internal: bool = False,
) -> None:
    text = _command_text(command)
    if shell:
        raise PermissionError("Blocked: shell execution is disabled by the security policy")
    if isinstance(command, str):
        executable_match = re.match(r'^\s*(?:"([^"]+)"|(\S+))', command)
        executable = next((part for part in executable_match.groups() if part), "") if executable_match else ""
        if ntpath.basename(executable).casefold() in {"docker", "docker.exe"}:
            if internal and _sandbox_docker_command(command):
                return
            raise PermissionError("Blocked: Docker is restricted to the internal sandbox")
        raise PermissionError("Blocked: string commands are not allowed; pass an explicit argument list")
    if not isinstance(command, (list, tuple)) or not command:
        raise PermissionError("Blocked: command must be a non-empty argument sequence")
    executable = str(command[0])
    if ntpath.basename(executable).casefold() in {"docker", "docker.exe"}:
        if internal and _sandbox_docker_command(command):
            return
        raise PermissionError("Blocked: Docker is restricted to the internal sandbox")
    if not internal and _SHELL_METACHARACTERS.search(text):
        raise PermissionError("Blocked: shell metacharacters are not allowed")
    if _BLOCKED_COMMAND.search(text):
        raise PermissionError("Blocked: dangerous command rejected by the security policy")
    executable = Path(str(command[0])).name.lower()
    allowed = _ALLOWED_USER_EXECUTABLES
    if internal:
        allowed = allowed | _INTERNAL_EXECUTABLES
    if executable not in allowed and not _is_launcher_game_executable(command):
        raise PermissionError(f"Blocked: executable '{executable}' is not whitelisted")
    if not internal:
        _validate_user_dev_args(executable, [str(part) for part in command[1:]])


def guarded_run(command, *args, **kwargs):
    validate_command(
        command,
        shell=bool(kwargs.get("shell", False)),
        internal=is_trusted_internal(),
    )
    return subprocess._original_run(command, *args, **kwargs)


def guarded_popen(command, *args, **kwargs):
    validate_command(
        command,
        shell=bool(kwargs.get("shell", False)),
        internal=is_trusted_internal(),
    )
    return subprocess._original_popen(command, *args, **kwargs)


def install_subprocess_guards() -> None:
    if not hasattr(subprocess, "_original_run"):
        subprocess._original_run = subprocess.run
    if not hasattr(subprocess, "_original_popen"):
        subprocess._original_popen = subprocess.Popen
    subprocess.run = guarded_run
    subprocess.Popen = guarded_popen


def resolve_safe_path(
    raw_path: str | Path,
    *,
    base_dir: str | Path | None = None,
    allow_policy_file: bool = False,
    allow_plugin_dir: bool = False,
    allow_config_dir: bool = False,
    allow_memory_file: bool = False,
) -> Path:
    raw = os.fspath(raw_path).strip().strip('"').strip("'")
    if not raw or "\x00" in raw:
        raise PermissionError("Blocked: invalid path")
    _, nt_tail = ntpath.splitdrive(raw)
    if ":" in nt_tail:
        raise PermissionError("Blocked: NTFS alternate data streams are forbidden")
    resolved = Path(raw).expanduser().resolve(strict=False)
    if any(":" in part for part in resolved.parts[1:]):
        raise PermissionError("Blocked: NTFS alternate data streams are forbidden")

    plugins_dir = (BASE_DIR / "plugins").resolve()
    config_dir = (BASE_DIR / "config").resolve()
    git_dir = (BASE_DIR / ".git").resolve()
    policy_dir = (BASE_DIR / "regole e vincoli").resolve()
    memory_file = (BASE_DIR / "memory" / "long_term.json").resolve()

    if resolved.is_relative_to(git_dir) or any(part.casefold() == ".git" for part in resolved.parts):
        raise PermissionError("Blocked: access to .git metadata is forbidden")
    if any(part.casefold() in {".ssh", ".aws", ".gnupg"} for part in resolved.parts):
        raise PermissionError("Blocked: access to credential directories is forbidden")
    name_lower = resolved.name.casefold()
    if name_lower == ".env" or name_lower.startswith(".env."):
        raise PermissionError("Blocked: access to .env files is forbidden")
    if resolved.suffix.casefold() in {".key", ".pem", ".pfx", ".p12"}:
        raise PermissionError("Blocked: access to private key files is forbidden")
    if not allow_memory_file and resolved == memory_file:
        raise PermissionError("Blocked: direct access to long_term.json is forbidden")
    if not allow_plugin_dir and resolved.is_relative_to(plugins_dir):
        raise PermissionError("Blocked: access to plugins directory is forbidden")
    if not allow_config_dir and resolved.is_relative_to(config_dir):
        raise PermissionError("Blocked: access to config directory is forbidden")
    if not allow_policy_file and (
        resolved.is_relative_to(policy_dir)
        or name_lower.startswith("regole e vincoli")
    ):
        raise PermissionError("Blocked: access to security policy files is forbidden")
    if base_dir is not None:
        allowed_base = Path(base_dir).expanduser().resolve(strict=False)
        if not resolved.is_relative_to(allowed_base):
            raise PermissionError("Blocked: path escapes allowed base directory")
    return resolved


def _is_luhn_valid(digits: str) -> bool:
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = int(ch)
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _redact_card_match(match: re.Match[str]) -> str:
    raw = match.group(0)
    digits = re.sub(r"[ -]", "", raw)
    if 13 <= len(digits) <= 19 and _CARD_IIN_RE.match(digits) and _is_luhn_valid(digits):
        return "[REDACTED]"
    return raw


def redact_sensitive(value):
    if isinstance(value, dict):
        return {key: redact_sensitive(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if not isinstance(value, str):
        return value
    redacted = value
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(lambda match: (
            f"{match.group(1)}{match.group(2)}[REDACTED]"
            if match.lastindex and match.lastindex >= 2
            else "[REDACTED]"
        ), redacted)
    return _CARD_CANDIDATE_RE.sub(_redact_card_match, redacted)


def redact_memory_file(path: Path) -> None:
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(redact_sensitive(data), indent=2, ensure_ascii=False), encoding="utf-8")


# ── QW-3: Risk classification (T0–T3) & symbolic allowlist helpers ──────────
# status: unverified (requires local verification via pytest in .venv).
# Feature flag `verify.v1` defaults to OFF (`False`).

from enum import Enum
from urllib.parse import urlparse

FLAG_VERIFY_V1_ENV = "JARVIS_FLAG_VERIFY_V1"
_FLAG_TRUTHY = frozenset({"1", "true", "yes", "on"})


class RiskTier(str, Enum):
    """Action risk levels aligned with WS-4.1."""

    T0 = "T0"  # read-only locale (nessuna conferma)
    T1 = "T1"  # write locale reversibile (auto-approve su ripetizione identica con esito ok)
    T2 = "T2"  # write irreversibile o effetto esterno (default se incerto)
    T3 = "T3"  # azioni distruttive, finanziarie o su credenziali (HITL sincrono obbligatorio)


DEFAULT_UNCERTAIN_TIER = RiskTier.T2

ACTION_RISK_TIERS: dict[str, RiskTier] = {
    # T0: read-only locale
    "get_system_status": RiskTier.T0,
    "list_monitors": RiskTier.T0,
    "read_active_page": RiskTier.T0,
    "workspace_reader": RiskTier.T0,
    "large_file_reader": RiskTier.T0,
    "accessibility_read_screen": RiskTier.T0,
    "memory_rag_search": RiskTier.T0,
    # T1: write locale reversibile
    "save_memory": RiskTier.T1,
    "file_processor_write": RiskTier.T1,
    "add_monitor": RiskTier.T1,
    "remove_monitor": RiskTier.T1,
    "open_app": RiskTier.T1,
    # T2: write irreversibile o effetto esterno
    "web_search": RiskTier.T2,
    "browser_control": RiskTier.T2,
    "n8n_bridge": RiskTier.T2,
    "send_email": RiskTier.T2,
    "external_api_post": RiskTier.T2,
    # T3: distruttivo / finanziario / credenziali
    "delete_file": RiskTier.T3,
    "shell_command": RiskTier.T3,
    "credential_access": RiskTier.T3,
    "financial_transaction": RiskTier.T3,
    "propose_rule_update": RiskTier.T3,
}


def is_risk_policy_enabled() -> bool:
    """Return True only when the `verify.v1` feature flag is explicitly enabled."""
    return os.environ.get(FLAG_VERIFY_V1_ENV, "0").strip().lower() in _FLAG_TRUTHY


def classify_action_risk(action_name: str) -> RiskTier:
    """Classify an action into T0–T3; defaults to T2 when unknown/uncertain."""
    key = str(action_name or "").strip().lower()
    if not key:
        return DEFAULT_UNCERTAIN_TIER
    return ACTION_RISK_TIERS.get(key, DEFAULT_UNCERTAIN_TIER)


class SessionApprovalTracker:
    """Tracks repeated T1 actions within a session.

    Only T1 actions with an identical (action_name, target_key) and prior
    outcome == "ok" may be auto-approved. T2 and T3 are NEVER auto-approved.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._approved_t1_ok: set[tuple[str, str]] = set()

    def record_outcome(self, action_name: str, target_key: str, outcome: str) -> None:
        tier = classify_action_risk(action_name)
        if tier is not RiskTier.T1:
            return
        if str(outcome or "").strip().lower() == "ok":
            with self._lock:
                self._approved_t1_ok.add((action_name.strip().lower(), str(target_key)))

    def can_auto_approve(self, action_name: str, target_key: str) -> bool:
        tier = classify_action_risk(action_name)
        if tier is RiskTier.T0:
            return True
        if tier is not RiskTier.T1:
            return False
        with self._lock:
            return (action_name.strip().lower(), str(target_key)) in self._approved_t1_ok


def is_allowed_domain(url_or_host: str, allowlist: set[str] | frozenset[str] | None = None) -> bool:
    """Symbolic domain allowlist check (deny-by-default when allowlist is empty)."""
    if not allowlist:
        return False
    raw = str(url_or_host or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        return False
    for entry in allowlist:
        allowed = entry.strip().rstrip(".").lower()
        if not allowed:
            continue
        if host == allowed or host.endswith(f".{allowed}"):
            return True
    return False


def is_allowed_recipient(recipient: str, allowlist: set[str] | frozenset[str] | None = None) -> bool:
    """Symbolic recipient allowlist check (deny-by-default when allowlist is empty)."""
    if not allowlist:
        return False
    target = str(recipient or "").strip().lower()
    if not target or "@" not in target:
        return False
    normalized = {entry.strip().lower() for entry in allowlist if entry.strip()}
    if target in normalized:
        return True
    domain = target.rsplit("@", 1)[-1]
    return f"@{domain}" in normalized

