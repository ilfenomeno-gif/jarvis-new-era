"""Structured, privacy-aware events for the local diagnostic recap agent."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}
_SECRET_VALUE = re.compile(
    r"(?i)(\b(?:authorization|api[_-]?key|token|password|secret|cookie)\b\s*[:=]\s*)"
    r"[^,\s;]+"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_LONG_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{48,}(?![A-Za-z0-9])")
_QUERY_SECRET = re.compile(r"(?i)([?&](?:key|token|access_token|api_key)=)[^&\s]+")
_PRIVATE_TEXT = re.compile(r"(?i)\b(prompt|transcript|recognized text|user input)\s*[:=]\s*.+$")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _redact_text(value: str) -> str:
    value = _BEARER.sub("Bearer [REDACTED]", value)
    value = _SECRET_VALUE.sub(r"\1[REDACTED]", value)
    value = _QUERY_SECRET.sub(r"\1[REDACTED]", value)
    value = _PRIVATE_TEXT.sub(r"\1=[REDACTED]", value)
    value = _EMAIL.sub("[EMAIL]", value)
    value = _LONG_TOKEN.sub("[REDACTED]", value)
    home = os.path.expanduser("~")
    if home and home != "~":
        value = re.sub(re.escape(home), "%USERPROFILE%", value, flags=re.IGNORECASE)
    return value


def _safe_value(value: Any, *, key: str = "", depth: int = 0) -> Any:
    if depth > 8:
        return "[TRUNCATED]"
    normalized_key = key.casefold().replace("-", "_")
    if any(part in normalized_key for part in ("token", "secret", "password", "api_key", "audio", "transcript", "prompt", "argument", "input")):
        return "[REDACTED]"
    if isinstance(value, Mapping):
        return {
            str(k): _safe_value(v, key=str(k), depth=depth + 1)
            for k, v in list(value.items())[:100]
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_safe_value(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return _redact_text(value[:2000])
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _redact_text(str(value)[:500])


def emit_event(
    kind: str,
    severity: str,
    message: str,
    *,
    source: str = "jarvis",
    metrics: Mapping[str, Any] | None = None,
    correlation_id: str | None = None,
    session_id: str | None = None,
    tags: Sequence[str] = (),
    logger: logging.Logger | None = None,
) -> None:
    """Write a safe structured event to the configured JARVIS JSONL session log."""
    normalized_severity = str(severity).strip().casefold()
    level = _LEVELS.get(normalized_severity)
    if level is None:
        raise ValueError(f"Unsupported diagnostic severity: {severity!r}")
    event_kind = _redact_text(str(kind).strip())[:100]
    event_source = _redact_text(str(source).strip())[:160]
    event_message = str(message).strip()
    if not event_kind or not event_source or not event_message:
        raise ValueError("kind, source, and message must not be empty")

    context: dict[str, Any] = {
        "kind": event_kind,
        "severity": normalized_severity,
        "source": event_source,
        "metrics": _safe_value(metrics or {}),
        "correlation_id": _safe_value(correlation_id),
        "session_id": _safe_value(session_id),
        "tags": _safe_value(list(tags)),
        "redacted": True,
    }
    (logger or logging.getLogger("jarvis.diagnostics.events")).log(
        level,
        "%s",
        _redact_text(event_message),
        extra={"component": event_source, "context": context},
    )
