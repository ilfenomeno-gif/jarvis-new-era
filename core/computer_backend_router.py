"""Deterministic multi-backend router with automatic escalation across UI tiers."""
from __future__ import annotations

import re
from dataclasses import dataclass

TIER_ORDER: tuple[str, ...] = (
    "native_cli_ipc",
    "cua_driver",
    "browser_cdp",
    "vision_input",
)

_BROWSER_PROCS = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "chrome", "edge", "firefox", "brave"})
_VISION_FIRST_KEYWORDS = frozenset({
    "blender",
    "obs",
    "obs64",
    "photoshop",
    "premiere",
    "afterfx",
    "davinci",
    "resolve",
    "unity",
    "unreal",
    "krita",
    "gimp",
    "autocad",
    "fusion360",
    "openscad",
    "figma",
    "canvas",
})
_NATIVE_RE = re.compile(
    r"\b(?:git|pytest|terminal|powershell|pwsh|shell|repository|repo|directory)\b",
    re.IGNORECASE,
)
_GUI_HINT_RE = re.compile(
    r"\b(?:finestra|window|schermo|screen|blocco\s*note|notepad|clicc\w*|click|mouse|desktop|app)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BackendDecision:
    backend: str
    reason: str
    target_app: str = ""


def _normalized_app(app_name: str) -> str:
    return str(app_name or "").strip().casefold()


def select_backend(
    *,
    app_name: str = "",
    goal: str = "",
    uia_rich: bool | None = None,
    cdp_available: bool = False,
    prefer_native: bool = True,
) -> BackendDecision:
    """Choose the highest-reliability automation backend for the target app and goal."""
    app = _normalized_app(app_name)
    goal_cf = str(goal or "").strip().casefold()

    if prefer_native and not app and _NATIVE_RE.search(goal_cf) and not _GUI_HINT_RE.search(goal_cf):
        return BackendDecision("native_cli_ipc", "native CLI/IPC matches non-GUI task", target_app="")

    if (app in _BROWSER_PROCS or (cdp_available and ("electron" in app or "browser" in goal_cf))) and (
        cdp_available or app in _BROWSER_PROCS
    ):
        return BackendDecision("browser_cdp", "browser/Electron target supports CDP/Playwright", target_app=app)

    if any(kw in app for kw in _VISION_FIRST_KEYWORDS):
        return BackendDecision("vision_input", "3D/Canvas/creative app requires visual input", target_app=app)

    if uia_rich is False:
        return BackendDecision("vision_input", "UIA tree has insufficient interactive nodes", target_app=app)

    if prefer_native and ("vscode" in app or app == "code.exe") and _NATIVE_RE.search(goal_cf):
        return BackendDecision("native_cli_ipc", "VS Code workspace command/terminal shortcut", target_app=app)

    return BackendDecision("cua_driver", "default background UI Automation driver", target_app=app)


def escalate_backend(current_backend: str, reason: str = "") -> str | None:
    """Return the next higher-compatibility backend tier, or None if already at vision_input."""
    cur = str(current_backend or "").strip()
    if cur not in TIER_ORDER:
        return "cua_driver"
    idx = TIER_ORDER.index(cur)
    if idx + 1 >= len(TIER_ORDER):
        return None
    # Skip browser_cdp when escalating from non-browser CUA failures directly to vision_input
    # unless explicitly indicated by reason.
    nxt = TIER_ORDER[idx + 1]
    if cur == "cua_driver" and nxt == "browser_cdp" and "cdp" not in str(reason).casefold():
        return "vision_input"
    return nxt
