"""Screen vision and desktop control for Jarvis.

`capture` is read-only and writes workspace/.screen/latest.png, which the live
session forwards to Gemini. `click`, `type`, `press` and `scroll` act on the real
desktop, so they are fail-closed: they run only inside a task the user approved
with `approve_task`, or after a keyed HUD confirmation. The model can never
approve its own input.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

PLUGIN = {
    "name": "screen_control",
    "description": (
        "See and control the user's desktop. action='capture' screenshots the whole screen "
        "(or region=[left,top,width,height]) to workspace/.screen/latest.png and shows it to you "
        "in the next message. 'click' (x,y), 'type' (text), 'press' (key, e.g. 'enter' or 'ctrl+l') "
        "and 'scroll' (amount, positive=up) require user confirmation on the HUD unless a task was "
        "approved with action='approve_task' (goal, minutes)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "capture | click | type | press | scroll | approve_task | revoke_task",
            },
            "region": {
                "type": "ARRAY",
                "items": {"type": "INTEGER"},
                "description": "capture only: [left, top, width, height] in screen pixels.",
            },
            "x": {"type": "INTEGER", "description": "click: horizontal screen coordinate."},
            "y": {"type": "INTEGER", "description": "click: vertical screen coordinate."},
            "button": {"type": "STRING", "description": "click: left (default) | right | middle."},
            "text": {"type": "STRING", "description": "type: text to type (max 1000 chars)."},
            "key": {"type": "STRING", "description": "press: a key or a modifier shortcut like ctrl+l."},
            "amount": {"type": "INTEGER", "description": "scroll: -10..10 (positive scrolls up)."},
            "goal": {"type": "STRING", "description": "approve_task: what the approved task will do."},
            "minutes": {"type": "INTEGER", "description": "approve_task: approval lifetime, 1-60 (default 15)."},
        },
        "required": ["action"],
    },
    "sandboxed": False,
}

SCOPE = "screen_control"
GRANT_KEY = "task"
MAX_TEXT = 1000
MAX_SCROLL = 10
DEFAULT_APPROVAL_MINUTES = 15
MAX_APPROVAL_MINUTES = 60
INPUT_ACTIONS = ("click", "type", "press", "scroll")
_capture_lock = threading.Lock()


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def screen_dir() -> Path:
    from plugins.fs_sandbox import FsSandbox

    return FsSandbox().roots[0] / ".screen"


def _parse_region(value: Any) -> dict[str, int] | None:
    if value in (None, "", []):
        return None
    if isinstance(value, str):
        value = [part for part in value.replace(";", ",").split(",") if part.strip()]
    if isinstance(value, dict):
        value = [value.get(k) for k in ("left", "top", "width", "height")]
    try:
        left, top, width, height = (int(v) for v in value)
    except (TypeError, ValueError):
        raise ValueError("region must be [left, top, width, height] integers.") from None
    if width < 1 or height < 1 or left < 0 or top < 0:
        raise ValueError("region needs left/top >= 0 and width/height >= 1.")
    return {"left": left, "top": top, "width": width, "height": height}


def _grab(region: dict[str, int] | None):
    """Return a PIL RGB image of the virtual desktop or of `region`."""
    from PIL import Image

    try:
        import mss

        with mss.mss() as session:
            monitor = region or dict(session.monitors[0])
            shot = session.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.rgb)
    except ImportError:
        from PIL import ImageGrab

        box = None
        if region:
            box = (region["left"], region["top"],
                   region["left"] + region["width"], region["top"] + region["height"])
        return ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")


def capture(region: Any = None) -> dict[str, Any]:
    """Screenshot to workspace/.screen/latest.png and return its metadata."""
    box = _parse_region(region)
    image = _grab(box)
    target = screen_dir()
    target.mkdir(parents=True, exist_ok=True)
    path = target / "latest.png"
    with _capture_lock:
        image.save(path, format="PNG")
    return {
        "ok": True,
        "action": "capture",
        "path": str(path),
        "width": int(image.width),
        "height": int(image.height),
        "region": box,
    }


def _agent_os():
    from core.agent_os import get_agent_os

    return get_agent_os()


def task_approved() -> bool:
    try:
        return bool(_agent_os().granted(SCOPE, GRANT_KEY))
    except Exception:
        return False


def revoke_task() -> None:
    try:
        _agent_os()._grants.pop((SCOPE, GRANT_KEY), None)
    except Exception:
        pass


def _validate_input(action: str, parameters: dict) -> dict[str, Any]:
    """Return the normalized parameters; raise ValueError on anything unsafe."""
    from core import computer_use

    if action == "click":
        x, y = parameters.get("x"), parameters.get("y")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (x, y)):
            raise ValueError("click needs integer x and y screen coordinates.")
        button = str(parameters.get("button") or "left").casefold()
        if button not in {"left", "right", "middle"}:
            raise ValueError("button must be left, right or middle.")
        return {"x": x, "y": y, "button": button}
    if action == "type":
        text = parameters.get("text")
        if not isinstance(text, str) or not text or len(text) > MAX_TEXT:
            raise ValueError(f"text must contain between 1 and {MAX_TEXT} characters.")
        return {"text": text}
    if action == "press":
        key = str(parameters.get("key") or "").strip().casefold()
        if "+" in key:
            return {"keys": computer_use._validated_hotkey(key)}
        return {"keys": [computer_use._validated_key(key)]}
    if action == "scroll":
        amount = parameters.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= abs(amount) <= MAX_SCROLL:
            raise ValueError(f"amount must be a non-zero integer within +/-{MAX_SCROLL}.")
        return {"amount": amount}
    raise ValueError(f"Unsupported input action: {action!r}.")


def _describe(action: str, args: dict[str, Any]) -> str:
    if action == "click":
        return f"click {args['button']} at ({args['x']}, {args['y']})"
    if action == "type":
        return f"type {len(args['text'])} characters"
    if action == "press":
        return "press " + "+".join(args["keys"])
    return f"scroll {'up' if args['amount'] > 0 else 'down'} by {abs(args['amount'])}"


def _execute_input(action: str, args: dict[str, Any]) -> str:
    from core import computer_use

    if computer_use.emergency_stop_triggered():
        raise PermissionError("Emergency stop is active; no input was sent.")
    import pyautogui

    pyautogui.FAILSAFE = True
    if action == "click":
        width, height = pyautogui.size()
        if not (0 <= args["x"] < width and 0 <= args["y"] < height):
            raise ValueError(
                f"Coordinates ({args['x']}, {args['y']}) are outside the screen ({width}, {height})."
            )
        pyautogui.click(args["x"], args["y"], button=args["button"])
    elif action == "type":
        pyautogui.write(args["text"], interval=0.01)
    elif action == "press":
        keys = args["keys"]
        pyautogui.hotkey(*keys) if len(keys) > 1 else pyautogui.press(keys[0])
    else:
        pyautogui.scroll(args["amount"] * 100)
    return f"Done: {_describe(action, args)}."


def _gated_input(action: str, parameters: dict) -> str:
    try:
        args = _validate_input(action, parameters)
    except ValueError as exc:
        return _json({"ok": False, "error": str(exc)})

    description = _describe(action, args)
    try:
        decision = _agent_os().mediate(
            SCOPE, {"action": action, **{k: parameters[k] for k in ("text", "key") if k in parameters}}
        )
    except Exception:
        decision = None
    if decision is not None and not decision.allowed:
        return _json({"ok": False, "error": decision.reason or "Blocked by Agent OS policy."})
    if task_approved():
        try:
            return _json({"ok": True, "action": action, "result": _execute_input(action, args),
                          "approved_by": "task"})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    from core import confirm

    def _run() -> str:
        try:
            return _execute_input(action, args)
        except Exception as exc:
            return f"Failed: {exc}"

    message = confirm.request(
        key="screen_control_input",
        title=f"Screen control: {description}",
        detail=(
            f"Jarvis wants to {description} on your desktop. "
            "Approve only if you asked for this."
        ),
        run=_run,
        require_keyed=True,
    )
    return _json({"ok": False, "pending_confirmation": True, "action": action, "message": message})


def _approve_task(parameters: dict) -> str:
    goal = str(parameters.get("goal") or "").strip()
    if not goal:
        return _json({"ok": False, "error": "approve_task requires a goal."})
    try:
        minutes = int(parameters.get("minutes") or DEFAULT_APPROVAL_MINUTES)
    except (TypeError, ValueError):
        minutes = DEFAULT_APPROVAL_MINUTES
    minutes = max(1, min(MAX_APPROVAL_MINUTES, minutes))

    from core import confirm

    def _run() -> str:
        _agent_os().grant(SCOPE, GRANT_KEY, ttl=minutes * 60)
        return f"Desktop input approved for {minutes} min: {goal[:120]}"

    message = confirm.request(
        key="screen_control_task",
        title=f"Approve desktop control for {minutes} min",
        detail=f"Task: {goal[:300]}\nClicks, typing, key presses and scrolling will run without further prompts.",
        run=_run,
        require_keyed=True,
    )
    return _json({"ok": False, "pending_confirmation": True, "action": "approve_task", "message": message})


def run(parameters: dict, player=None, session_memory=None) -> str:
    parameters = parameters or {}
    action = str(parameters.get("action") or "capture").strip().casefold()
    if action == "capture":
        try:
            return _json(capture(parameters.get("region")))
        except Exception as exc:
            return _json({"ok": False, "action": "capture", "error": str(exc)})
    if action in INPUT_ACTIONS:
        return _gated_input(action, parameters)
    if action == "approve_task":
        return _approve_task(parameters)
    if action == "revoke_task":
        revoke_task()
        return _json({"ok": True, "result": "Desktop input approval revoked."})
    return _json({"ok": False, "error": f"Unknown action {action!r}."})
