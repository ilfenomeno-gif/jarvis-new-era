"""Fail-closed command policy loading and analysis."""

from __future__ import annotations

import hashlib
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_DEFAULT_POLICY = Path(__file__).resolve().parents[1] / "config" / "terminal_policy.yaml"
_SHELL_OPERATORS = {";", "&&", "||", "|", ">", ">>", "<", "<<", "&"}
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class TerminalPolicyError(ValueError):
    """The terminal policy is missing or invalid."""


@dataclass(frozen=True)
class PolicyResult:
    allowed: bool
    blocked: bool
    requires_override: bool
    reason: str
    command: str
    argv: tuple[str, ...] = ()


@dataclass(frozen=True)
class TerminalPolicy:
    version: int
    allowed_executables: frozenset[str]
    blocked_patterns: tuple[tuple[re.Pattern[str], str], ...]
    deny_commands: tuple[str, ...]
    require_override_commands: tuple[str, ...]
    timeout_seconds: float
    max_output_bytes: int
    source: Path
    content: str
    sha256: str


def _normalize_cmd(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().replace("\\", "/")).casefold()


def _matches_deny(command: str, deny_commands: tuple[str, ...]) -> bool:
    normalized = _normalize_cmd(command)
    for denied in deny_commands:
        pattern = _normalize_cmd(denied)
        if not pattern:
            continue
        regex = re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".")
        if re.fullmatch(regex, normalized) or re.match(rf"{regex}(?:\s|$)", normalized):
            return True
    return False


def _matches_require_override(command: str, prefixes: tuple[str, ...]) -> bool:
    normalized = _normalize_cmd(command)
    return any(
        normalized == prefix or normalized.startswith(prefix + " ")
        for item in prefixes
        if (prefix := _normalize_cmd(item))
    )


def load_policy(path: str | Path | None = None) -> TerminalPolicy:
    policy_path = Path(path) if path is not None else _DEFAULT_POLICY
    try:
        content = policy_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TerminalPolicyError(
            f"Cannot read terminal policy {policy_path}: {type(exc).__name__}."
        ) from None
    try:
        raw: Any = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise TerminalPolicyError(
            f"Invalid terminal policy YAML ({type(exc).__name__})."
        ) from None
    if not isinstance(raw, dict):
        raise TerminalPolicyError("Terminal policy must be a YAML object.")

    version = raw.get("version")
    executables = raw.get("allowed_executables")
    patterns = raw.get("blocked_patterns")
    if isinstance(version, bool) or version != 1:
        raise TerminalPolicyError("Terminal policy version must be 1.")
    if (
        not isinstance(executables, list)
        or not executables
        or any(not isinstance(item, str) or not item.strip() for item in executables)
    ):
        raise TerminalPolicyError("allowed_executables must be a non-empty string list.")
    if not isinstance(patterns, list):
        raise TerminalPolicyError("blocked_patterns must be a list.")

    deny_raw = raw.get("deny_commands", [])
    override_raw = raw.get("require_override_commands", [])
    timeout = raw.get("timeout_seconds", 30)
    max_output = raw.get("max_output_bytes", 8000)
    if not isinstance(deny_raw, list) or any(not isinstance(x, str) for x in deny_raw):
        raise TerminalPolicyError("deny_commands must be a string list.")
    if not isinstance(override_raw, list) or any(not isinstance(x, str) for x in override_raw):
        raise TerminalPolicyError("require_override_commands must be a string list.")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 120:
        raise TerminalPolicyError("timeout_seconds must be between 0 and 120.")
    if isinstance(max_output, bool) or not isinstance(max_output, int) or not 1 <= max_output <= 1_000_000:
        raise TerminalPolicyError("max_output_bytes must be between 1 and 1000000.")

    compiled: list[tuple[re.Pattern[str], str]] = []
    for item in patterns:
        if not isinstance(item, dict):
            raise TerminalPolicyError("Each blocked pattern must be a YAML object.")
        expression, reason = item.get("pattern"), item.get("reason")
        if not isinstance(expression, str) or not isinstance(reason, str) or not reason.strip():
            raise TerminalPolicyError("Each blocked pattern needs a pattern and reason.")
        try:
            compiled.append((re.compile(expression), reason.strip()))
        except re.error as exc:
            raise TerminalPolicyError(
                f"Invalid blocked command regex ({exc.__class__.__name__})."
            ) from None
    return TerminalPolicy(
        version=version,
        allowed_executables=frozenset(item.strip().casefold() for item in executables),
        blocked_patterns=tuple(compiled),
        deny_commands=tuple(deny_raw),
        require_override_commands=tuple(override_raw),
        timeout_seconds=float(timeout),
        max_output_bytes=max_output,
        source=policy_path.resolve(),
        content=content,
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


class TerminalGuard:
    def __init__(self, policy_path: str | Path | None = None) -> None:
        self.policy = load_policy(policy_path)

    @staticmethod
    def _parse(command: str) -> tuple[str, ...]:
        if not isinstance(command, str) or not command.strip():
            raise ValueError("Command must be non-empty text.")
        if len(command) > 10_000 or _CONTROL_CHARS.search(command):
            raise ValueError("Command contains invalid control characters or exceeds 10 KB.")
        posix = os.name != "nt"
        try:
            lexer = shlex.shlex(command, posix=posix, punctuation_chars=";&|<>")
            lexer.whitespace_split = True
            lexer.commenters = ""
            raw_tokens = list(lexer)
        except ValueError as exc:
            raise ValueError("Command quoting is invalid.") from exc
        if not raw_tokens:
            raise ValueError("Command must be non-empty text.")
        if any(token in _SHELL_OPERATORS for token in raw_tokens):
            raise ValueError("Shell operators are not supported; commands run without a shell.")
        if not posix:
            cleaned = []
            for tok in raw_tokens:
                if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {'"', "'"}:
                    cleaned.append(tok[1:-1])
                else:
                    cleaned.append(tok)
            argv = tuple(cleaned)
        else:
            argv = tuple(raw_tokens)
        return argv

    def inspect(self, command: str) -> PolicyResult:
        try:
            argv = self._parse(command)
        except ValueError as exc:
            return PolicyResult(
                allowed=False,
                blocked=True,
                requires_override=False,
                reason=str(exc),
                command=command if isinstance(command, str) else "",
            )
        normalized = " ".join(argv)
        if _matches_deny(normalized, self.policy.deny_commands):
            return PolicyResult(
                allowed=False,
                blocked=True,
                requires_override=False,
                reason="Command matches the terminal deny-list.",
                command=command,
                argv=argv,
            )
        for pattern, reason in self.policy.blocked_patterns:
            if pattern.search(normalized):
                return PolicyResult(
                    allowed=False,
                    blocked=True,
                    requires_override=False,
                    reason=reason,
                    command=command,
                    argv=argv,
                )
        executable = Path(argv[0]).name.casefold()
        if executable in self.policy.allowed_executables and argv[0].casefold() != executable:
            return PolicyResult(
                allowed=False,
                blocked=True,
                requires_override=False,
                reason=f"Path-qualified executable '{argv[0]}' is not permitted.",
                command=command,
                argv=argv,
            )
        if executable == "ipconfig" and (
            argv[0].casefold() != "ipconfig"
            or tuple(arg.casefold() for arg in argv[1:]) not in ((), ("/all",))
        ):
            return PolicyResult(
                allowed=False, blocked=True, requires_override=False,
                reason="Only ipconfig and ipconfig /all are permitted.",
                command=command, argv=argv,
            )
        if executable == "ping" and (
            argv[0].casefold() != "ping"
            or len(argv) != 2
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}", argv[1])
        ):
            return PolicyResult(
                allowed=False, blocked=True, requires_override=False,
                reason="Only ping followed by a single host is permitted.",
                command=command, argv=argv,
            )
        if _matches_require_override(normalized, self.policy.require_override_commands):
            return PolicyResult(
                allowed=False,
                blocked=True,
                requires_override=True,
                reason="Command requires explicit confirmation override.",
                command=command,
                argv=argv,
            )
        if executable not in self.policy.allowed_executables:
            return PolicyResult(
                allowed=False,
                blocked=True,
                requires_override=True,
                reason=f"Executable '{executable}' is not in the allowed command policy.",
                command=command,
                argv=argv,
            )
        return PolicyResult(
            allowed=True,
            blocked=False,
            requires_override=False,
            reason="Command matches the allowlist and no blocked pattern.",
            command=command,
            argv=argv,
        )
