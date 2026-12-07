"""Guarded, non-shell terminal execution and ephemeral single-use OTP overrides."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.guardrails import trusted_internal_subprocess
from core.internal_workflow import default_database_path
from core.phone_channel import PhoneMessage
from core.sqlite_utils import open_sqlite
from core.terminal_guard import PolicyResult, TerminalGuard

OVERRIDE_TOKEN = "AUTORIZZO OVERRIDE"


class OverrideRequired(PermissionError):
    def __init__(self, result: PolicyResult) -> None:
        self.result = result
        super().__init__(
            f"Command requires OTP override ({result.reason}). "
            f"Issue challenge and reply: AUTORIZZO OVERRIDE <OTP>: {result.command}"
        )


class CommandBlocked(PermissionError):
    pass


class TerminalExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class CommandResult:
    command: str
    return_code: int
    stdout: str
    stderr: str
    duration_ms: float = 0.0
    cwd: str = ""
    truncated: bool = False
    policy_decision: str = "allowed"


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _command_digest(command: str) -> str:
    normalized = " ".join(command.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class TerminalAgent:
    def __init__(
        self,
        guard: TerminalGuard | None = None,
        *,
        database_path: str | Path | None = None,
        runner: Runner = subprocess.run,
        timeout_seconds: float = 10,
    ) -> None:
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 0 < timeout_seconds <= 120
        ):
            raise ValueError("timeout_seconds must be greater than 0 and at most 120.")
        self.guard = guard or TerminalGuard()
        self.database_path = (
            Path(database_path) if database_path is not None else default_database_path()
        )
        self.runner = runner
        self.timeout_seconds = float(timeout_seconds)
        self._challenge_lock = threading.Lock()
        self._override_challenges: dict[str, tuple[str, float]] = {}
        self._initialize()

    @contextmanager
    def _connect(self):
        with open_sqlite(self.database_path) as connection:
            yield connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS terminal_policies (
                    policy_hash TEXT PRIMARY KEY,
                    policy_path TEXT NOT NULL,
                    policy_yaml TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS terminal_overrides (
                    override_id TEXT PRIMARY KEY,
                    occurred_at TEXT NOT NULL,
                    command TEXT NOT NULL,
                    block_reason TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    return_code INTEGER,
                    duration_seconds REAL NOT NULL DEFAULT 0
                );
                """
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO terminal_policies (
                    policy_hash, policy_path, policy_yaml, recorded_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    self.guard.policy.sha256,
                    str(self.guard.policy.source),
                    self.guard.policy.content,
                    _now(),
                ),
            )

    @staticmethod
    def _argv_for_execution(argv: tuple[str, ...]) -> tuple[str, ...]:
        # Windows has no standalone echo executable. Use Python to print the same
        # already-tokenized arguments rather than invoking cmd.exe or a shell.
        if os.name == "nt" and Path(argv[0]).name.casefold() == "echo":
            script = "import sys; print(' '.join(sys.argv[1:]))"
            return (sys.executable, "-c", script, *argv[1:])
        return argv

    def _run(
        self,
        result: PolicyResult,
        *,
        cwd: str | Path | None = None,
        policy_decision: str = "allowed",
    ) -> CommandResult:
        from core.guardrails import resolve_safe_path

        resolved_cwd: Path | None = None
        if cwd is not None:
            resolved_cwd = resolve_safe_path(cwd)
            if not resolved_cwd.is_dir():
                raise TerminalExecutionError(f"Invalid working directory: {resolved_cwd}")
        t0 = time.perf_counter()
        run_kwargs: dict = {
            "shell": False,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": self.timeout_seconds,
            "check": False,
        }
        if resolved_cwd is not None:
            run_kwargs["cwd"] = str(resolved_cwd)
        try:
            with trusted_internal_subprocess():
                completed = self.runner(
                    self._argv_for_execution(result.argv),
                    **run_kwargs,
                )
        except subprocess.TimeoutExpired:
            raise TerminalExecutionError(
                f"Command exceeded the {self.timeout_seconds:g}-second execution limit."
            ) from None
        except OSError as exc:
            raise TerminalExecutionError(
                f"Command could not be started ({type(exc).__name__})."
            ) from None
        except Exception as exc:
            raise TerminalExecutionError(
                f"Command execution failed ({type(exc).__name__})."
            ) from None
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        max_bytes = int(getattr(self.guard.policy, "max_output_bytes", 8000) or 8000)
        raw_out = completed.stdout or ""
        raw_err = completed.stderr or ""
        truncated = (
            len(raw_out.encode("utf-8", errors="replace")) > max_bytes
            or len(raw_err.encode("utf-8", errors="replace")) > max_bytes
        )
        return CommandResult(
            command=result.command,
            return_code=completed.returncode,
            stdout=raw_out,
            stderr=raw_err,
            duration_ms=duration_ms,
            cwd=str(resolved_cwd) if resolved_cwd is not None else "",
            truncated=truncated,
            policy_decision=policy_decision,
        )

    def execute(self, command: str, *, cwd: str | Path | None = None) -> CommandResult:
        result = self.guard.inspect(command)
        if result.requires_override:
            raise OverrideRequired(result)
        if result.blocked or not result.allowed:
            raise CommandBlocked(f"Hard-blocked by policy (no override): {result.reason}")
        return self._run(result, cwd=cwd, policy_decision="allowed")

    def execute_visible(self, command: str) -> int:
        """Launch one allowlisted command in a new visible Windows console."""
        if os.name != "nt":
            raise TerminalExecutionError(
                "Visible terminal sessions are supported on Windows only."
            )
        result = self.guard.inspect(command)
        if result.requires_override:
            raise OverrideRequired(result)
        if result.blocked or not result.allowed:
            raise CommandBlocked(result.reason)
        creation_flag = getattr(subprocess, "CREATE_NEW_CONSOLE", None)
        if creation_flag is None:
            raise TerminalExecutionError("Windows console creation is unavailable.")
        try:
            with trusted_internal_subprocess():
                process = subprocess.Popen(
                    self._argv_for_execution(result.argv),
                    shell=False,
                    creationflags=creation_flag,
                    close_fds=True,
                )
        except OSError as exc:
            raise TerminalExecutionError(
                f"Command could not be started ({type(exc).__name__})."
            ) from None
        return int(process.pid)

    def issue_override_challenge(self, command: str, *, ttl_seconds: float = 120.0) -> str:
        """Issue a single-use cryptographic OTP bound to one exact command."""
        result = self.guard.inspect(command)
        if result.blocked and not result.requires_override:
            raise CommandBlocked(result.reason)
        if not result.requires_override:
            raise ValueError("Override challenge is only valid for an overrideable command.")
        token = secrets.token_urlsafe(12)
        expires_at = time.monotonic() + max(1.0, float(ttl_seconds))
        digest = _command_digest(command)
        with self._challenge_lock:
            now = time.monotonic()
            self._override_challenges = {
                k: v for k, v in self._override_challenges.items() if v[1] > now
            }
            self._override_challenges[token] = (digest, expires_at)
        return token

    def _consume_override_token(self, command: str, token: str) -> bool:
        if not isinstance(token, str) or not token.strip() or token.strip() == OVERRIDE_TOKEN:
            return False
        candidate = token.strip()
        expected_digest = _command_digest(command)
        now = time.monotonic()
        with self._challenge_lock:
            matched_key = None
            for stored_tok, (digest, expires_at) in list(self._override_challenges.items()):
                if expires_at <= now:
                    self._override_challenges.pop(stored_tok, None)
                    continue
                if hmac.compare_digest(candidate, stored_tok) and hmac.compare_digest(
                    expected_digest, digest
                ):
                    matched_key = stored_tok
            if matched_key is None:
                return False
            self._override_challenges.pop(matched_key, None)
            return True

    def execute_with_override(
        self,
        command: str,
        token: str,
        *,
        user_id: str | None = None,
    ) -> CommandResult:
        result = self.guard.inspect(command)
        if result.blocked and not result.requires_override:
            raise CommandBlocked(result.reason)
        if not result.requires_override:
            raise ValueError("Override is only valid for a command blocked by policy.")
        if not result.argv:
            raise CommandBlocked("Malformed commands cannot be overridden.")
        if not self._consume_override_token(command, token):
            raise PermissionError("A valid explicit override token is required.")
        safe_user_id = str(user_id or "")[:200]
        override_id = uuid.uuid4().hex
        started = datetime.now(UTC)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO terminal_overrides (
                    override_id, occurred_at, command, block_reason,
                    user_id, status
                ) VALUES (?, ?, ?, ?, ?, 'running')
                """,
                (
                    override_id,
                    started.isoformat(timespec="milliseconds"),
                    command,
                    result.reason,
                    safe_user_id,
                ),
            )
        try:
            command_result = self._run(result)
        except TerminalExecutionError as exc:
            self._finish_override(
                override_id,
                "failed",
                None,
                (datetime.now(UTC) - started).total_seconds(),
            )
            raise exc
        self._finish_override(
            override_id,
            "completed" if command_result.return_code == 0 else "failed",
            command_result.return_code,
            (datetime.now(UTC) - started).total_seconds(),
        )
        return command_result

    def _finish_override(
        self,
        override_id: str,
        status: str,
        return_code: int | None,
        duration: float,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE terminal_overrides SET status = ?, return_code = ?,
                    duration_seconds = ? WHERE override_id = ?
                """,
                (status, return_code, max(0.0, duration), override_id),
            )

    def handle_phone_override(self, message: PhoneMessage) -> str:
        match = re.match(
            rf"^\s*{re.escape(OVERRIDE_TOKEN)}\s+([A-Za-z0-9_-]{{8,64}})\s*:\s*(.+?)\s*$",
            message.text,
            re.IGNORECASE | re.DOTALL,
        )
        if match is None:
            return (
                "Formato richiesto: AUTORIZZO OVERRIDE <codice>: <comando>. "
                "L'autorizzazione OTP vale per un solo comando."
            )
        token = match.group(1).strip()
        command = match.group(2).strip()
        try:
            result = self.execute_with_override(
                command,
                token,
                user_id=message.sender_id,
            )
        except (CommandBlocked, OverrideRequired, PermissionError, ValueError) as exc:
            return f"Override non eseguito: {exc}"
        except TerminalExecutionError as exc:
            return f"Override fallito: {exc}"
        output = result.stdout.strip() or result.stderr.strip() or "(nessun output)"
        return (
            f"Comando autorizzato completato con codice {result.return_code}:\n"
            f"{output[:2000]}"
        )
