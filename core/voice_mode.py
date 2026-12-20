"""Voice mode configuration and feature flag helper (QW-1).

status: unverified (requires local execution in .venv).
Feature flag `voice.local` defaults to OFF (`False`) until verified green locally.
"""
from __future__ import annotations

import os
from typing import Literal

VoiceMode = Literal["local", "cloud", "auto"]
VALID_VOICE_MODES: frozenset[str] = frozenset({"local", "cloud", "auto"})

FLAG_VOICE_LOCAL_ENV = "JARVIS_FLAG_VOICE_LOCAL"
VOICE_MODE_ENV = "JARVIS_VOICE_MODE"
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def is_voice_local_enabled() -> bool:
    """Return True only when the `voice.local` feature flag is explicitly enabled."""
    return os.environ.get(FLAG_VOICE_LOCAL_ENV, "0").strip().lower() in _TRUTHY


def get_voice_mode(default: VoiceMode = "auto") -> VoiceMode:
    """Return the active voice mode (`local` | `cloud` | `auto`)."""
    raw = os.environ.get(VOICE_MODE_ENV, "").strip().lower()
    if raw in VALID_VOICE_MODES:
        return raw  # type: ignore[return-value]
    return default
