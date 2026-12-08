"""Resolve bundled (read-only) and writable locations for source and frozen (.exe) runs."""

from __future__ import annotations

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_base_path() -> Path:
    """Root of bundled read-only files (plugins/, prompts/, config examples)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return _SOURCE_ROOT


def get_writable_path() -> Path:
    """Root for files the app creates (workspace/, local config, audit logs).

    Frozen: next to the executable, never the temporary/bundle directory.
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return _SOURCE_ROOT
