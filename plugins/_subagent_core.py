"""Shared building blocks of the sub-agent supervisor (kept dependency-free so every part can import them).

``plugins.subagents`` is the public facade: it re-exports everything defined here, so existing imports keep working.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

_PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_URL_RE = re.compile(r"https?://[^\s)>\]\"'`]+")
_WRITE_GOAL_RE = re.compile(
    r"\b(scriv\w*|salv(?:a|are|ami|ato)|crea(?:re)?\s+(?:un\s+|il\s+|dei\s+)?files?|genera(?:re)?\s+(?:un\s+|il\s+)?file"
    r"|write|save|create\s+(?:a\s+|the\s+)?files?)\b", re.I)
# Sub-supervisor teams for hierarchical delegation: a team step is expanded into its own plan.
TEAMS: dict[str, tuple[str, ...]] = {
    "research": ("researcher", "browser"),
    "code": ("architect", "implementer", "reviewer"),
}


@dataclass(frozen=True)
class Role:
    name: str
    prompt: str
    tools: tuple[str, ...]


class Interrupted(Exception):
    """Raised between model calls when a stop was requested or a budget is spent."""


def _slug(value: str) -> str:
    value = str(value or "").strip() or "adhoc"
    if not _PROJECT_RE.match(value):
        raise ValueError("project must match [A-Za-z0-9][A-Za-z0-9_-]{0,63}")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_json(text: str) -> dict | None:
    """First JSON object in ``text`` (models often wrap it in prose or fences)."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None
