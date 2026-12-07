"""Cua Driver bridge: background UI automation of any Windows app via UI Automation.

Wraps the installed ``cua-driver`` CLI (https://github.com/trycua/cua). Typical loop:
list_apps/launch_app -> get_window_state (returns [N] element tokens) -> click/type_text/hotkey
-> get_window_state again to verify. Mutating calls go through HUD approval and Agent OS policy.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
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
    "list_apps", "list_windows", "get_window_state", "get_desktop_state",
    "launch_app", "bring_to_front", "click", "double_click", "type_text",
    "press_key", "scroll", "set_value",
}
_ACTIONS = sorted({"status", "tools", "screen_size", "hotkey", "call", "attach", *_DIRECT})
_TIMEOUT = 40
_LAUNCH_TIMEOUT = 90
_MIN_TIMEOUT = 5
_MAX_TIMEOUT = 120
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


def _resolve_timeout(raw: Any, *, default: int = _TIMEOUT) -> int:
    if isinstance(raw, bool) or raw in (None, ""):
        return default
    try:
        val = int(float(raw))
    except (TypeError, ValueError):
        return default
    return max(_MIN_TIMEOUT, min(_MAX_TIMEOUT, val))


def _run(
    exe: str,
    args: list[str],
    stdin: str | None = None,
    timeout: int | float = _TIMEOUT,
) -> tuple[int, str]:
    from core.guardrails import trusted_internal_subprocess

    with trusted_internal_subprocess():
        proc = subprocess.run(
            [exe, *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return proc.returncode, (proc.stdout or proc.stderr or "").strip()


def _invoke_run(
    exe: str,
    args: list[str],
    stdin: str | None = None,
    timeout: int | float = _TIMEOUT,
) -> tuple[int, str]:
    # Preserve 3-arg compatibility with callers/tests that monkeypatch _run(exe, args, stdin=None).
    if timeout == _TIMEOUT:
        return _run(exe, args, stdin)
    try:
        return _run(exe, args, stdin, timeout=timeout)
    except TypeError:
        return _run(exe, args, stdin)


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


_STATE_LOCK = threading.Lock()
_DAEMON_LOCK = threading.Lock()
_MAX_SNAPSHOTS = 64
_LAST_SNAPSHOT: dict[Any, str] = {}
_ACTIVE: dict[str, Any] = {}  # pid of the app launched last; the model never sees the launch result
_STATE_KEYS = ("snapshot_id", "pid", "window_id", "window_title", "truncated", "tree_markdown")


def _is_daemon_down_output(out: str) -> bool:
    cf = str(out or "").casefold()
    return "daemon is not running" in cf or "pipe\\cua-driver" in cf or "pipe/cua-driver" in cf


def _spawn_daemon_detached(exe: str) -> None:
    from core.guardrails import trusted_internal_subprocess

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    with trusted_internal_subprocess():
        subprocess.Popen(
            [exe, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )


def _ensure_daemon_running(exe: str) -> bool:
    """Start `cua-driver serve` in the background when the daemon pipe is not active."""
    if not exe or not Path(exe).is_file():
        return False
    with _DAEMON_LOCK:
        code, _out = _invoke_run(exe, ["status"], timeout=5)
        if code == 0:
            return True
        try:
            _spawn_daemon_detached(exe)
        except OSError as exc:
            _log.warning("Failed to start cua-driver daemon: %s", exc)
            return False
        for _ in range(8):
            time.sleep(0.5)
            code, _out = _invoke_run(exe, ["status"], timeout=5)
            if code == 0:
                return True
        return False


def _paste_text_foreground(text: str) -> bool:
    """Type or paste text safely into the active foreground window using clipboard + Ctrl+V."""
    from core.computer_use import emergency_stop_triggered

    if emergency_stop_triggered():
        return False
    try:
        import pyautogui
        import pyperclip

        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        return True
    except Exception as exc:
        _log.debug("Foreground paste fallback failed: %s", exc)
        return False


def get_active_pid() -> int | None:
    """Return the last launched positive process ID tracked for CUA actions."""
    with _STATE_LOCK:
        pid = _ACTIVE.get("pid")
        return pid if isinstance(pid, int) and pid > 0 else None


_SESSION_TOOLS = {
    "get_window_state",
    "get_desktop_state",
    "bring_to_front",
    "click",
    "double_click",
    "type_text",
    "press_key",
    "hotkey",
    "scroll",
    "set_value",
}
_SESSION = "jarvis"
_TOKEN_RE = re.compile(r"\[\d+\]")


def is_window_uia_rich(state: dict[str, Any] | str, min_elements: int = 3) -> bool:
    """Return True if a UIA window state exposes enough interactive elements for CUA."""
    data: dict[str, Any] | None = None
    if isinstance(state, str):
        try:
            parsed = json.loads(state)
            if isinstance(parsed, dict):
                data = parsed
        except ValueError:
            return len(_TOKEN_RE.findall(state)) >= min_elements
    elif isinstance(state, dict):
        data = state
    if not data:
        return False
    nested_output = data.get("output")
    if isinstance(nested_output, str) and "tree_markdown" not in data and "controls" not in data:
        return is_window_uia_rich(nested_output, min_elements=min_elements)
    controls = data.get("controls")
    if isinstance(controls, list):
        return len(controls) >= min_elements
    tree = str(data.get("tree_markdown") or "")
    return len(_TOKEN_RE.findall(tree)) >= min_elements


def _snapshot_key(session: str, pid_key: Any) -> Any:
    return pid_key if session == _SESSION else (session, pid_key)


def _call(
    exe: str,
    tool: str,
    args: dict[str, Any],
    *,
    session: str = _SESSION,
    timeout: int = _TIMEOUT,
) -> dict[str, Any]:
    if tool not in _ALLOWED_TOOLS:
        return {"ok": False, "error": f"tool {tool!r} is not allowed; use one of {sorted(_ALLOWED_TOOLS)}"}
    if tool in _SESSION_TOOLS:
        # element tokens only stay valid inside one named driver session
        args = {**args, "session": session}
    code, out = _invoke_run(exe, ["call", tool, json.dumps(args, ensure_ascii=False)], timeout=timeout)
    if code != 0 and _is_daemon_down_output(out) and _ensure_daemon_running(exe):
        code, out = _invoke_run(exe, ["call", tool, json.dumps(args, ensure_ascii=False)], timeout=timeout)
    out = _slim(out)
    if tool == "get_window_state" and code == 0:
        try:
            data = json.loads(out)
            if data.get("snapshot_id"):
                pid_key = data.get("pid")
                key = _snapshot_key(session, pid_key)
                with _STATE_LOCK:
                    _LAST_SNAPSHOT.pop(key, None)
                    _LAST_SNAPSHOT[key] = data["snapshot_id"]
                    while len(_LAST_SNAPSHOT) > _MAX_SNAPSHOTS:
                        _LAST_SNAPSHOT.pop(next(iter(_LAST_SNAPSHOT)))
            out = json.dumps({k: data.get(k) for k in _STATE_KEYS}, ensure_ascii=False)
        except ValueError:
            pass
    return {"ok": code == 0, "tool": tool, "output": _clip(out)}


def _window_list(exe: str, **flt: Any) -> list[dict]:
    code, out = _run(exe, ["call", "list_windows", json.dumps(flt)])
    if code != 0 and _is_daemon_down_output(out) and _ensure_daemon_running(exe):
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
    "vscode": "code.exe",
    "vs code": "code.exe",
    "code": "code.exe",
    "explorer": "explorer.exe",
    "esplora file": "explorer.exe",
    "terminal": "wt.exe",
    "wt": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "pwsh.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "firefox": "firefox.exe",
    "blender": "blender.exe",
    "obs": "obs64.exe",
    "obs studio": "obs64.exe",
    "photoshop": "Photoshop.exe",
    "discord": "Discord.exe",
    "spotify": "Spotify.exe",
    "excel": "EXCEL.EXE",
    "word": "WINWORD.EXE",
}


def _launch(exe: str, args: dict[str, Any], *, session: str = _SESSION, timeout: int = _LAUNCH_TIMEOUT) -> dict[str, Any]:
    """Launch and report the windows that appeared: single-instance apps (e.g. Notepad)
    reuse another process, so the returned pid alone can be a dead launcher."""
    alias = _APP_ALIASES.get(str(args.get("name", "")).strip().casefold())
    if alias and "path" not in args:
        if "!" in alias:
            args = {**{k: v for k, v in args.items() if k != "name"}, "bundle_id": alias}
        else:
            args = {**args, "name": alias}
    before = {w.get("window_id") for w in _window_list(exe)}
    result = _call(exe, "launch_app", args, session=session, timeout=timeout)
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
        win_pid = window.get("pid")
        if (
            isinstance(win_pid, int)
            and not isinstance(win_pid, bool)
            and win_pid > 0
            and window.get("app_name") != "explorer.exe"
        ):
            kernel.grant("cua_pid", win_pid)
            with _STATE_LOCK:
                _ACTIVE["pid"] = win_pid
    launched_pid = launched.get("pid")
    if (
        launched.get("new_windows")
        and isinstance(launched_pid, int)
        and not isinstance(launched_pid, bool)
        and launched_pid > 0
    ):
        kernel.grant("cua_pid", launched_pid)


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


def _grant_pid(pid: int | None) -> None:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return
    try:
        from core.agent_os import get_agent_os

        get_agent_os().grant("cua_pid", pid)
    except Exception:
        pass
    with _STATE_LOCK:
        _ACTIVE["pid"] = pid


def _attach_window(exe: str, p: dict[str, Any]) -> dict[str, Any]:
    """Attach JARVIS's active CUA target to an already-open window without relaunching."""
    windows = _window_list(exe)
    target_pid = p.get("pid")
    title_q = str(p.get("title") or p.get("query") or "").strip().casefold()
    app_q = str(p.get("app") or p.get("name") or "").strip().casefold()

    matches: list[dict] = []
    for win in windows:
        if target_pid not in (None, "") and not isinstance(target_pid, bool):
            try:
                if int(win.get("pid") or -1) != int(target_pid):
                    continue
            except (TypeError, ValueError):
                continue
        if app_q:
            app_name = str(win.get("app_name") or "").casefold()
            if app_q not in app_name:
                continue
        if title_q:
            win_title = str(win.get("title") or "").casefold()
            if title_q not in win_title:
                continue
        matches.append(win)

    if not matches:
        return {"ok": False, "error": "No matching open window found.", "windows_checked": len(windows)}

    visible = [w for w in matches if w.get("is_on_screen") and not w.get("minimized")] or matches
    chosen = max(visible, key=lambda w: w.get("z_index") if isinstance(w.get("z_index"), int) else -1)
    win_pid = chosen.get("pid")
    if isinstance(win_pid, int) and not isinstance(win_pid, bool) and win_pid > 0:
        with _STATE_LOCK:
            _ACTIVE["pid"] = win_pid
        from core.unrestricted_mode import is_unrestricted_active

        if is_unrestricted_active():
            _grant_pid(win_pid)
    return {
        "ok": True,
        "attached": {
            "pid": chosen.get("pid"),
            "window_id": chosen.get("window_id"),
            "title": chosen.get("title"),
            "app_name": chosen.get("app_name"),
        },
        "matches": len(matches),
    }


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
    session = str(p.get("session") or _SESSION).strip() or _SESSION
    default_to = _LAUNCH_TIMEOUT if action == "launch_app" else _TIMEOUT
    timeout = _resolve_timeout(p.get("timeout"), default=default_to)
    try:
        if action == "status":
            code, out = _invoke_run(exe, ["status"], timeout=timeout)
            if (
                code != 0
                and p.get("auto_start", True)
                and (_is_daemon_down_output(out) or Path(exe).is_file())
                and _ensure_daemon_running(exe)
            ):
                code, out = _invoke_run(exe, ["status"], timeout=timeout)
            return json.dumps({"ok": code == 0, "status": out, "path": exe})
        if action == "tools":
            return json.dumps({"ok": True, "tools": sorted(_ALLOWED_TOOLS)})
        if action == "screen_size":
            return json.dumps(_call(exe, "get_screen_size", {}, session=session, timeout=timeout), ensure_ascii=False)
        if action == "attach":
            return json.dumps(_attach_window(exe, p), ensure_ascii=False)
        if action == "call":
            raw = p.get("args_json") or "{}"
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            return json.dumps(
                _call(exe, str(p.get("tool") or ""), args, session=session, timeout=timeout),
                ensure_ascii=False,
            )

        args: dict[str, Any] = {}
        for key in (
            "pid", "window_id", "element_token", "name", "path", "text", "query",
            "x", "y", "app", "max_elements", "since", "value", "key", "direction", "amount",
        ):
            if p.get(key) not in (None, ""):
                args[key] = p[key]
        if (
            action in {
                "get_window_state",
                "bring_to_front",
                "click",
                "double_click",
                "type_text",
                "press_key",
                "hotkey",
                "scroll",
                "set_value",
            }
            and not args.get("pid")
        ):
            active_pid = get_active_pid()
            if active_pid is not None:
                args["pid"] = active_pid
                args.pop("window_id", None)
        if action == "get_window_state" and "window_id" not in args and "pid" in args:
            window_id = _resolve_window(exe, args["pid"])
            if window_id is not None:
                args["window_id"] = window_id
        index = p.get("element_index")
        if index not in (None, "") and "element_token" not in args:
            with _STATE_LOCK:
                snap = _LAST_SNAPSHOT.get(_snapshot_key(session, args.get("pid")))
                if snap is None and session != _SESSION:
                    snap = _LAST_SNAPSHOT.get(args.get("pid"))
            if snap is None:
                return json.dumps({"ok": False, "error": "call get_window_state first"})
            args["element_token"] = f"{snap}:{int(index)}"
        if (
            action in {
                "bring_to_front",
                "click",
                "double_click",
                "type_text",
                "press_key",
                "hotkey",
                "scroll",
                "set_value",
            }
            and "window_id" not in args
            and "pid" in args
        ):
            window_id = _resolve_window(exe, args["pid"])
            if window_id is not None:
                args["window_id"] = window_id
        if action == "launch_app":
            launched = _launch(exe, args, session=session, timeout=timeout)
            if launched.get("ok"):
                _grant_launched(launched)
            return json.dumps(launched, ensure_ascii=False)
        if action == "hotkey":
            keys = p.get("keys")
            if isinstance(keys, str):
                keys = [k.strip() for k in keys.replace("+", ",").split(",") if k.strip()]
            args["keys"] = keys or []
            return json.dumps(_call(exe, "hotkey", args, session=session, timeout=timeout), ensure_ascii=False)
        if action == "type_text":
            res = _call(exe, "type_text", args, session=session, timeout=timeout)
            out_cf = str(res.get("output") or "").casefold()
            raw_text = str(args.get("text") or "")
            if ("delivery_failed" in out_cf or not res.get("ok")) and raw_text:
                already_present = False
                if res.get("ok") and "pid" in args:
                    st_args = {k: args[k] for k in ("pid", "window_id") if k in args}
                    st_res = _call(exe, "get_window_state", st_args, session=session, timeout=timeout)
                    probe = raw_text.splitlines()[0].strip()[:24]
                    if st_res.get("ok") and probe and probe in str(st_res.get("output") or ""):
                        already_present = True
                        res["delivery"] = "verified_via_window_state"
                if not already_present:
                    btf_args = {k: args[k] for k in ("pid", "window_id") if k in args}
                    if btf_args:
                        _call(exe, "bring_to_front", btf_args, session=session, timeout=timeout)
                        time.sleep(0.15)
                    res = _call(exe, "type_text", args, session=session, timeout=timeout)
                    out_cf = str(res.get("output") or "").casefold()
                    if "delivery_failed" in out_cf and _paste_text_foreground(raw_text):
                        res = {
                            "ok": True,
                            "tool": "type_text",
                            "delivery": "foreground_paste_fallback",
                            "output": res.get("output", ""),
                        }
            return json.dumps(res, ensure_ascii=False)
        return json.dumps(_call(exe, action, args, session=session, timeout=timeout), ensure_ascii=False)
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": f"cua-driver timed out after {timeout}s"})
    except (ValueError, TypeError, OSError) as exc:
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})


TOOL = {
    "name": "cua_driver",
    "description": (
        "Operate any Windows desktop app in the background through UI Automation (Cua Driver). "
        "Loop: list_apps/attach/launch_app -> get_window_state(pid) returns the UI tree "
        "with [N] element tokens -> click/double_click/type_text/press_key/scroll/set_value/hotkey "
        "-> get_window_state again to read and verify the result. "
        "Supports already-open windows via action='attach' and multi-window sessions."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": _ACTIONS},
            "pid": {"type": "INTEGER", "description": "Target process id (from list_apps/attach/launch_app)."},
            "window_id": {"type": "INTEGER", "description": "Window handle when the pid has several windows."},
            "session": {"type": "STRING", "description": "Optional CUA driver session name for parallel windows."},
            "element_token": {"type": "STRING", "description": "Token '<snapshot>:N' from get_window_state."},
            "element_index": {"type": "INTEGER", "description": "The [N] number from the last get_window_state; token is built automatically."},
            "name": {"type": "STRING", "description": "App name for launch_app, attach, or filter."},
            "title": {"type": "STRING", "description": "Window title substring for action='attach'."},
            "path": {"type": "STRING", "description": "Executable path for launch_app."},
            "text": {"type": "STRING", "description": "Text for type_text."},
            "value": {"type": "STRING", "description": "Value for set_value."},
            "key": {"type": "STRING", "description": "Key name for press_key."},
            "keys": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Key chord for hotkey."},
            "direction": {"type": "STRING", "description": "Scroll direction (up/down/left/right)."},
            "amount": {"type": "INTEGER", "description": "Scroll delta."},
            "x": {"type": "INTEGER"},
            "y": {"type": "INTEGER"},
            "query": {"type": "STRING", "description": "Filter for get_window_state or attach."},
            "timeout": {"type": "INTEGER", "description": "Optional command timeout in seconds (5-120)."},
            "tool": {"type": "STRING", "description": "Driver tool name for action=call."},
            "args_json": {"type": "STRING", "description": "JSON arguments for action=call."},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": cua_driver,
}
