"""Append-only JSONL audit trail for connector and tool calls."""
from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

_SENSITIVE_MARKERS = ("token", "secret", "password", "authorization", "api_key", "apikey")


def _redact(value):
    from core.guardrails import redact_sensitive

    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if any(m in str(k).lower() for m in _SENSITIVE_MARKERS) else _redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return redact_sensitive(value)
    return value


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def record(self, *, tool: str, outcome: str, skill: str | None = None,
               scope: str | None = None, connector: str | None = None,
               arguments: dict | None = None, detail: str = "") -> dict:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tool": tool,
            "connector": connector,
            "skill": skill,
            "scope": scope,
            "outcome": outcome,
            "arguments": _redact(arguments or {}),
            "detail": _redact(detail),
        }
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def record_confirmation(
        self, *, task_id: str, step_id: str, action: str,
        decision: str, context_hash: str,
    ) -> dict:
        if decision not in {
            "request", "approved", "denied", "expired", "unavailable",
            "rejected", "context_changed", "execution_started", "executed",
            "execution_failed", "unrestricted_auto",
        }:
            raise ValueError("Invalid confirmation decision")
        entry = {
            "task_id": task_id,
            "step_id": step_id,
            "action": action,
            "decision": decision,
            "timestamp": datetime.now(UTC).isoformat(),
            "context_hash": context_hash,
        }
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def entries(self) -> list[dict]:
        if not self._path.exists():
            return []
        out = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
