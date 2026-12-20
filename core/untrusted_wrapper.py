"""External content untrusted-data wrapper (QW-2).

status: unverified (requires local execution in .venv).
Feature flag `verify.v1` defaults to OFF (`False`) until verified green locally.

Defense-in-depth note: wrapping external content in [UNTRUSTED]...[/UNTRUSTED]
reduces prompt-injection risk alongside deterministic capability bounds
(resolve_safe_path, allowlists, synchronous HITL). It is NOT a standalone
guarantee against all prompt injection techniques.
"""
from __future__ import annotations

import logging
import os
import re

LOGGER = logging.getLogger(__name__)
FLAG_VERIFY_V1_ENV = "JARVIS_FLAG_VERIFY_V1"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_SOURCE_SAFE_RE = re.compile(r"[^a-zA-Z0-9._:-]+")

EXTERNAL_SOURCES: frozenset[str] = frozenset({
    "web",
    "document",
    "ocr",
    "email",
    "mcp",
    "n8n",
    "tool_output",
})


def is_verify_v1_enabled() -> bool:
    """Return True only when the `verify.v1` feature flag is explicitly enabled."""
    return os.environ.get(FLAG_VERIFY_V1_ENV, "0").strip().lower() in _TRUTHY


def _sanitize_source(source: str) -> str:
    cleaned = _SOURCE_SAFE_RE.sub("_", str(source or "unknown").strip())
    return cleaned[:64] or "unknown"


def wrap_untrusted(content: str, source: str, *, force: bool = False) -> str:
    """Wrap external content in [UNTRUSTED]...[/UNTRUSTED] and emit a structured log.

    When `verify.v1` is OFF and `force=False`, returns `content` unchanged.
    """
    text = str(content)
    if not force and not is_verify_v1_enabled():
        return text
    src = _sanitize_source(source)
    LOGGER.info(
        "Wrapped untrusted external content",
        extra={"component": "core.untrusted_wrapper", "source": src, "length": len(text)},
    )
    if text.startswith("[UNTRUSTED") and text.rstrip().endswith("[/UNTRUSTED]"):
        return text
    return f"[UNTRUSTED source={src}]\n{text}\n[/UNTRUSTED]"


def wrap_if_external(content: str, source: str, *, force: bool = False) -> str:
    """Wrap `content` only if `source` belongs to known external categories."""
    src_norm = str(source or "").strip().lower()
    if src_norm in EXTERNAL_SOURCES or src_norm.startswith(("mcp_", "n8n_")):
        return wrap_untrusted(content, src_norm, force=force)
    return str(content)
