"""Modular runtime subsystems extracted from main.py."""

from __future__ import annotations

import importlib
import sys


def get_main_module():
    """Return the active main.py module whether imported or executed as __main__."""
    mod = sys.modules.get("main")
    if mod is not None:
        return mod
    main_mod = sys.modules.get("__main__")
    if main_mod is not None and hasattr(main_mod, "JarvisLive"):
        return main_mod
    return importlib.import_module("main")
