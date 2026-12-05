"""Cua Driver bridge: background UI automation of any Windows app via UI Automation.

Wraps the installed ``cua-driver`` CLI (https://github.com/trycua/cua). Typical loop:
list_apps/launch_app -> get_window_state (returns [N] element tokens) -> click/type_text/hotkey
-> get_window_state again to verify. Mutating calls go through HUD approval and Agent OS policy.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

_log = logging.getLogger("actions.cua_driver")

_ALLOWED_TOOLS = {
    "list_apps", "list_windows", "get_window_state", "get_screen_size", "get_desktop_state",
    "launch_app", "bring_to_front", "click", "double_click", "type_text", "press_key",
    "hotkey", "scroll", "set_value",
}
_DIRECT = {
    "list_apps", "list_windows", "get_window_state", "launch_app", "click", "type_text",
}
_ACTIONS = sorted({"status", "tools", "screen_size", "hotkey", "call", *_DIRECT})
_TIMEOUT = 40
_MAX_OUT = 12000


def find_driver() -> str | None:
    env = os.environ.get("CUA_DRIVER_PATH")
    if env and Path(env).is_file():
        return env
    found = shutil.which("cua-driver")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    for candidate in (
        Path(local) / "Programs" / "Cua" / "cua-driver" / "bin" / "cua-driver.exe",
        Path.home() / ".cua-driver" / "packages" / "current" / "cua-driver.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _run(exe: str, args: list[str], stdin: str | None = None) -> tuple[int, str]:
    from core.guardrails import trusted_internal_subprocess

    with trusted_internal_subprocess():
        proc = subprocess.run(
            [exe, *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return proc.returncode, (proc.stdout or proc.stderr or "").strip()


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_OUT else text[:_MAX_OUT] + "\n...[truncated]"


def _slim(out: str) -> str:
    """Drop inline base64 screenshots: they would flood the model context."""
    try:
        data = json.loads(out)
    except ValueError:
        return out
    if isinstance(data, dict):
        for key in [k for k in data if k.endswith("_b64")]:
            data[key] = "<omitted>"
        return json.dumps(data, ensure_ascii=False)
    return out


_LAST_SNAPSHOT: dict[Any, str] = {}
_ACTIVE: dict[str, Any] = {}  # pid of the app launched last; the model never sees the launch result
_STATE_KEYS = ("snapshot_id", "pid", "window_id", "window_title", "truncated", "tree_markdown")


_SESSION_TOOLS = {"get_window_state", "click", "double_click", "type_text", "press_key",
                  "hotkey", "scroll", "set_value"}
_SESSION = "jarvis"


def _call(exe: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool not in _ALLOWED_TOOLS:
        return {"ok": False, "error": f"tool {tool!r} is not allowed; use one of {sorted(_ALLOWED_TOOLS)}"}
    if tool in _SESSION_TOOLS:
        # element tokens only stay valid inside one named driver session
        args = {**args, "session": _SESSION}
    code, out = _run(exe, ["call", tool, json.dumps(args, ensure_ascii=False)])
    out = _slim(out)
    if tool == "get_window_state" and code == 0:
        try:
            data = json.loads(out)
            if data.get("snapshot_id"):
                _LAST_SNAPSHOT[data.get("pid")] = data["snapshot_id"]
            out = json.dumps({k: data.get(k) for k in _STATE_KEYS}, ensure_ascii=False)
        except ValueError:
            pass
    return {"ok": code == 0, "tool": tool, "output": _clip(out)}


def _window_list(exe: str, **flt: Any) -> list[dict]:
    code, out = _run(exe, ["call", "list_windows", json.dumps(flt)])
    if code != 0:
        return []
    try:
        return json.loads(out).get("windows", [])
    except ValueError:
        return []


_APP_ALIASES = {
    "notepad": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
    "blocco note": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
    "paint": "Microsoft.Paint_8wekyb3d8bbwe!App",
    "calculator": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
    "calcolatrice": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
}


def _launch(exe: str, args: dict[str, Any]) -> dict[str, Any]:
    """Launch and report the windows that appeared: single-instance apps (e.g. Notepad)
    reuse another process, so the returned pid alone can be a dead launcher."""
    alias = _APP_ALIASES.get(str(args.get("name", "")).strip().casefold())
    if alias and "path" not in args:
        args = {**{k: v for k, v in args.items() if k != "name"}, "bundle_id": alias}
    before = {w.get("window_id") for w in _window_list(exe)}
    result = _call(exe, "launch_app", args)
    if not result["ok"]:
        return result
    new: list[dict] = []
    for _ in range(8):
        time.sleep(0.5)
        new = [w for w in _window_list(exe) if w.get("window_id") not in before]
        if new:
            break
    result["new_windows"] = [
        {"pid": w.get("pid"), "window_id": w.get("window_id"), "title": w.get("title"),
         "app_name": w.get("app_name")} for w in new
    ]
    if new:
        result["hint"] = "Use new_windows[0].pid and window_id for get_window_state/click/type_text."
    return result


def _grant_launched(launched: dict[str, Any]) -> None:
    """Apps launched here (after HUD approval) can be clicked/typed into without re-asking."""
    from core.agent_os import get_agent_os

    kernel = get_agent_os()
    for window in launched.get("new_windows", []):
        if window.get("pid") is not None and window.get("app_name") != "explorer.exe":
            kernel.grant("cua_pid", window["pid"])
            _ACTIVE["pid"] = window["pid"]
            kernel.grant("cua_pid", 0)
    if launched.get("new_windows") and launched.get("pid") is not None:
        kernel.grant("cua_pid", launched["pid"])


def _resolve_window(exe: str, pid: Any) -> int | None:
    """The driver requires an explicit window_id; pick the pid's frontmost visible window."""
    windows = _window_list(exe, pid=int(pid))
    visible = [w for w in windows if w.get("is_on_screen") and not w.get("minimized")] or windows
    if not visible:
        return None
    best = max(visible, key=lambda w: w.get("z_index") if isinstance(w.get("z_index"), int) else -1)
    return best.get("window_id")


def cua_driver(parameters: dict[str, Any] | None = None, **_context: Any) -> str:
    result = _cua_driver(parameters)
    _log.info("cua_driver %s -> %s", (parameters or {}).get("action"), result[:160])
    return result


def _cua_driver(parameters: dict[str, Any] | None) -> str:
    p = parameters or {}
    action = str(p.get("action", "")).strip().casefold()
    if action not in _ACTIONS:
        return json.dumps({"ok": False, "error": f"Unsupported action {action!r}; use {_ACTIONS}."})
    exe = find_driver()
    if exe is None:
        return json.dumps({
            "ok": False,
            "error": "cua-driver is not installed. Run: irm https://cua.ai/driver/install.ps1 | iex",
        })
    try:
        if action == "status":
            code, out = _run(exe, ["status"])
            return json.dumps({"ok": code == 0, "status": out, "path": exe})
        if action == "tools":
            return json.dumps({"ok": True, "tools": sorted(_ALLOWED_TOOLS)})
        if action == "screen_size":
            return json.dumps(_call(exe, "get_screen_size", {}), ensure_ascii=False)
        if action == "call":
            raw = p.get("args_json") or "{}"
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            return json.dumps(_call(exe, str(p.get("tool") or ""), args), ensure_ascii=False)

        args: dict[str, Any] = {}
        for key in ("pid", "window_id", "element_token", "name", "path", "text", "query",
                    "x", "y", "app", "max_elements", "since"):
            if p.get(key) not in (None, ""):
                args[key] = p[key]
        if action in {"get_window_state", "click", "type_text", "hotkey"} and _ACTIVE.get("pid") and not args.get("pid"):
            args["pid"] = _ACTIVE["pid"]
            args.pop("window_id", None)
        if action == "get_window_state" and "window_id" not in args and "pid" in args:
            window_id = _resolve_window(exe, args["pid"])
            if window_id is not None:
                args["window_id"] = window_id
        index = p.get("element_index")
        if index not in (None, "") and "element_token" not in args:
            snap = _LAST_SNAPSHOT.get(args.get("pid"))
            if snap is None:
                return json.dumps({"ok": False, "error": "call get_window_state first"})
            args["element_token"] = f"{snap}:{int(index)}"
        if action in {"click", "type_text", "hotkey"} and "window_id" not in args and "pid" in args:
            window_id = _resolve_window(exe, args["pid"])
            if window_id is not None:
                args["window_id"] = window_id
        if action == "launch_app":
            launched = _launch(exe, args)
            if launched.get("ok"):
                _grant_launched(launched)
            return json.dumps(launched, ensure_ascii=False)
        if action == "hotkey":
            keys = p.get("keys")
            if isinstance(keys, str):
                keys = [k.strip() for k in keys.replace("+", ",").split(",") if k.strip()]
            args["keys"] = keys or []
            return json.dumps(_call(exe, "hotkey", args), ensure_ascii=False)
        return json.dumps(_call(exe, action, args), ensure_ascii=False)
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": f"cua-driver timed out after {_TIMEOUT}s"})
    except (ValueError, TypeError, OSError) as exc:
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})


TOOL = {
    "name": "cua_driver",
    "description": (
        "Operate any Windows desktop app in the background through UI Automation (Cua Driver). "
        "Loop: list_apps or launch_app(name='calculator') -> get_window_state(pid) returns the UI tree "
        "with [N] element tokens -> click(pid, element_token) / type_text(pid, text, element_token) / "
        "hotkey(pid, keys) -> get_window_state again to read and verify the result. "
        "Use this to use apps like Calculator, Notepad, Paint or legacy programs."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": _ACTIONS},
            "pid": {"type": "INTEGER", "description": "Target process id (from list_apps/launch_app)."},
            "window_id": {"type": "INTEGER", "description": "Window handle when the pid has several windows."},
            "element_token": {"type": "STRING", "description": "Token '<snapshot>:N' from get_window_state."},
            "element_index": {"type": "INTEGER", "description": "The [N] number from the last get_window_state; token is built automatically."},
            "name": {"type": "STRING", "description": "App name for launch_app or filter."},
            "path": {"type": "STRING", "description": "Executable path for launch_app."},
            "text": {"type": "STRING", "description": "Text for type_text."},
            "keys": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Key chord for hotkey."},
            "x": {"type": "INTEGER"}, "y": {"type": "INTEGER"},
            "query": {"type": "STRING", "description": "Filter for get_window_state."},
            "tool": {"type": "STRING", "description": "Driver tool name for action=call."},
            "args_json": {"type": "STRING", "description": "JSON arguments for action=call."},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": cua_driver,
}
