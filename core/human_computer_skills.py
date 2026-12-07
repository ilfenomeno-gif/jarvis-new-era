"""Unified human-level OS skills: full mouse, keyboard, Unicode typing, windows, apps, browser & shell."""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import io
import json
import logging
import os
import subprocess
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from typing import Any

from core import computer_use
from core.guardrails import trusted_internal_subprocess
from core.unrestricted_mode import is_unrestricted_active

_log = logging.getLogger("jarvis.human_skills")

SUPPORTED_HUMAN_ACTIONS: frozenset[str] = frozenset({
    "click",
    "double_click",
    "right_click",
    "move",
    "drag",
    "scroll",
    "type_text",
    "press_key",
    "hotkey",
    "cua_click",
    "cua_type",
    "open_app",
    "focus_window",
    "list_windows",
    "open_url",
    "clipboard_read",
    "clipboard_write",
    "run_shell",
    "wait",
})

_FOREGROUND_INPUT_ACTIONS: frozenset[str] = frozenset({
    "click",
    "double_click",
    "right_click",
    "move",
    "drag",
    "scroll",
    "type_text",
    "press_key",
    "hotkey",
})

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "ctl": "ctrl",
    "meta": "win",
    "windows": "win",
    "super": "win",
    "cmd": "win",
    "return": "enter",
    "esc": "escape",
    "del": "delete",
    "bs": "backspace",
    "pgup": "pageup",
    "pgdn": "pagedown",
}


@dataclass(frozen=True)
class SkillResult:
    ok: bool
    action: str
    output: str = ""
    error: str = ""


def _screen_dimensions() -> tuple[int, int]:
    try:
        import pyautogui

        w, h = pyautogui.size()
        return max(1, int(w)), max(1, int(h))
    except Exception:
        return 1920, 1080


def scale_coordinates(
    x: int | float,
    y: int | float,
    screen_w: int,
    screen_h: int,
    *,
    normalized: bool = False,
) -> tuple[int, int]:
    """Convert normalized (0..1000) or raw coordinates into clamped screen pixels."""
    sw = max(1, int(screen_w))
    sh = max(1, int(screen_h))
    fx = float(x)
    fy = float(y)
    if normalized:
        px = round((fx / 1000.0) * (sw - 1))
        py = round((fy / 1000.0) * (sh - 1))
    else:
        px = round(fx)
        py = round(fy)
    return max(0, min(sw - 1, px)), max(0, min(sh - 1, py))


def _normalize_key(key: str) -> str:
    clean = str(key or "").strip().casefold()
    return _KEY_ALIASES.get(clean, clean)


def _active_window_title_win32() -> str:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or ""
    except Exception:
        return ""


def _focus_window_win32(title_sub: str) -> bool:
    if os.name != "nt" or not title_sub:
        return False
    target = title_sub.casefold()
    matched_hwnds: list[int] = []

    try:
        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if target in (buf.value or "").casefold():
                    matched_hwnds.append(hwnd)
                    return False
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        if matched_hwnds:
            hwnd = matched_hwnds[0]
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception as exc:
        _log.debug("Win32 focus fallback error: %s", exc)
    return False


def _safe_grab_screen():
    with contextlib.suppress(Exception):
        raw = computer_use.capture_screen()
        img = raw[0] if isinstance(raw, tuple) and raw else raw
        if hasattr(img, "size"):
            return img
    with contextlib.suppress(Exception):
        from PIL import ImageGrab

        img = ImageGrab.grab(all_screens=True)
        if hasattr(img, "size"):
            return img
    return None


def capture_observation(*, target_app: str = "", include_uia: bool = True) -> dict[str, Any]:
    """Capture screen JPEG, dimensions, foreground window info, perceptual hash & UIA summary."""
    image = _safe_grab_screen()
    screen_w, screen_h = _screen_dimensions()
    phash = "no_screen"
    image_bytes = b""
    if image is not None:
        try:
            screen_w, screen_h = int(image.size[0]), int(image.size[1])
            phash = computer_use.perceptual_hash(image)
            resized = image.convert("RGB")
            if screen_w > 1280:
                new_h = max(1, round(screen_h * (1280.0 / screen_w)))
                resized = resized.resize((1280, new_h))
            buf = io.BytesIO()
            resized.save(buf, format="JPEG", quality=75)
            image_bytes = buf.getvalue()
        except Exception as exc:
            _log.debug("capture_observation image encode fallback: %s", exc)
            screen_w, screen_h = _screen_dimensions()
            phash = "no_screen"
            image_bytes = b""

    fg_pid_hwnd, fg_proc = (0, "")
    with contextlib.suppress(Exception):
        fg_pid_hwnd, fg_proc = computer_use.foreground_process()
    fg_title = _active_window_title_win32()

    uia_tree = ""
    uia_rich: bool | None = None
    windows_summary: list[dict[str, Any]] = []
    if include_uia:
        with contextlib.suppress(Exception):
            from actions.cua_driver import cua_driver, get_active_pid, is_window_uia_rich

            state_raw = cua_driver(
                {"action": "get_window_state", "pid": get_active_pid()}
                if get_active_pid() is not None
                else {"action": "list_windows"}
            )
            parsed = json.loads(state_raw)
            out_raw = parsed.get("output")
            if isinstance(out_raw, str):
                uia_tree = out_raw[:3500]
                if "tree_markdown" in out_raw:
                    uia_rich = is_window_uia_rich(out_raw)
                with contextlib.suppress(ValueError):
                    inner = json.loads(out_raw)
                    if isinstance(inner, dict) and isinstance(inner.get("windows"), list):
                        windows_summary = [
                            {
                                "pid": w.get("pid"),
                                "title": str(w.get("title") or "")[:80],
                                "app": str(w.get("app_name") or ""),
                            }
                            for w in inner["windows"][:15]
                        ]

    return {
        "image_bytes": image_bytes,
        "mime_type": "image/jpeg",
        "screen_width": int(screen_w),
        "screen_height": int(screen_h),
        "perceptual_hash": phash,
        "foreground_hwnd": int(fg_pid_hwnd),
        "foreground_process": fg_proc,
        "window_title": fg_title,
        "target_app": target_app or fg_proc,
        "uia_tree": uia_tree,
        "uia_rich": uia_rich,
        "windows": windows_summary,
        "state_hash": hashlib.sha256(f"{phash}:{fg_proc}:{fg_title}".encode()).hexdigest()[:12],
    }


def _type_text_unicode_safe(text: str, *, enter: bool = False) -> None:
    import pyautogui

    needs_paste = any(ord(ch) > 127 or ch in "\n\r\t" for ch in text) or len(text) > 120
    if needs_paste:
        import pyperclip

        prev_clip: str | None = None
        with contextlib.suppress(Exception):
            prev_clip = pyperclip.paste()
        try:
            pyperclip.copy(text)
            time.sleep(0.03)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.05)
        finally:
            if prev_clip is not None:
                with contextlib.suppress(Exception):
                    pyperclip.copy(prev_clip)
    else:
        pyautogui.write(text, interval=0.015)

    if enter:
        pyautogui.press("enter")


def execute_human_action(
    action: str,
    args: dict[str, Any] | None = None,
    *,
    screen_size: tuple[int, int] | None = None,
    normalized: bool = False,
) -> SkillResult:
    """Execute one human-level OS action while honoring Kill-Switch and Unrestricted policy."""
    act = str(action or "").strip().casefold()
    params = dict(args or {})

    computer_use._check_emergency_stop()
    if act not in SUPPORTED_HUMAN_ACTIONS:
        return SkillResult(ok=False, action=act, error=f"Unsupported human action: {act!r}")

    if act in _FOREGROUND_INPUT_ACTIONS and not is_unrestricted_active():
        computer_use.require_allowed_foreground()

    sw, sh = screen_size or _screen_dimensions()

    try:
        if act in {"click", "double_click", "right_click"}:
            import pyautogui

            px, py = scale_coordinates(params["x"], params["y"], sw, sh, normalized=normalized)
            button = "right" if act == "right_click" else str(params.get("button") or "left")
            clicks = 2 if act == "double_click" else max(1, int(params.get("clicks") or 1))
            pyautogui.click(px, py, clicks=clicks, button=button)
            return SkillResult(ok=True, action=act, output=f"{act} at ({px}, {py})")

        if act == "move":
            import pyautogui

            px, py = scale_coordinates(params["x"], params["y"], sw, sh, normalized=normalized)
            dur = max(0.0, min(2.0, float(params.get("duration", 0.15))))
            pyautogui.moveTo(px, py, duration=dur)
            return SkillResult(ok=True, action=act, output=f"moved to ({px}, {py})")

        if act == "drag":
            import pyautogui

            x1, y1 = scale_coordinates(params["x1"], params["y1"], sw, sh, normalized=normalized)
            x2, y2 = scale_coordinates(params["x2"], params["y2"], sw, sh, normalized=normalized)
            dur = max(0.1, min(3.0, float(params.get("duration", 0.35))))
            btn = str(params.get("button") or "left")
            pyautogui.moveTo(x1, y1)
            pyautogui.dragTo(x2, y2, duration=dur, button=btn)
            return SkillResult(ok=True, action=act, output=f"dragged ({x1}, {y1}) -> ({x2}, {y2})")

        if act == "scroll":
            import pyautogui

            if params.get("x") is not None and params.get("y") is not None:
                px, py = scale_coordinates(params["x"], params["y"], sw, sh, normalized=normalized)
                pyautogui.moveTo(px, py)
            direction = str(params.get("direction") or "down").strip().casefold()
            amount = max(1, min(20, abs(int(params.get("amount") or 3))))
            delta = amount * 120 if direction == "up" else -amount * 120
            if direction in {"left", "right"} and hasattr(pyautogui, "hscroll"):
                pyautogui.hscroll(-amount * 120 if direction == "left" else amount * 120)
            else:
                pyautogui.scroll(delta)
            return SkillResult(ok=True, action=act, output=f"scrolled {direction} x{amount}")

        if act == "type_text":
            text = str(params.get("text") or "")
            if not text:
                return SkillResult(ok=False, action=act, error="text must be non-empty")
            _type_text_unicode_safe(text, enter=bool(params.get("enter", False)))
            return SkillResult(ok=True, action=act, output=f"typed {len(text)} chars")

        if act == "press_key":
            import pyautogui

            key = _normalize_key(str(params.get("key") or ""))
            if not key:
                return SkillResult(ok=False, action=act, error="key is required")
            pyautogui.press(key)
            return SkillResult(ok=True, action=act, output=f"pressed {key}")

        if act == "hotkey":
            import pyautogui

            raw_keys = params.get("keys")
            if isinstance(raw_keys, str):
                parts = [_normalize_key(k) for k in raw_keys.replace("+", ",").split(",") if k.strip()]
            elif isinstance(raw_keys, (list, tuple)):
                parts = [_normalize_key(str(k)) for k in raw_keys if str(k).strip()]
            else:
                parts = []
            if not parts:
                return SkillResult(ok=False, action=act, error="keys list is required")
            pyautogui.hotkey(*parts)
            return SkillResult(ok=True, action=act, output=f"hotkey {'+'.join(parts)}")

        if act in {"cua_click", "cua_type"}:
            from actions.cua_driver import cua_driver

            mapped = "click" if act == "cua_click" else "type_text"
            raw = cua_driver({"action": mapped, **params})
            parsed = json.loads(raw)
            return SkillResult(
                ok=bool(parsed.get("ok")),
                action=act,
                output=raw[:500],
                error="" if parsed.get("ok") else str(parsed.get("error") or parsed.get("output") or ""),
            )

        if act == "open_app":
            name = str(params.get("name") or "").strip()
            path = str(params.get("path") or "").strip()
            if not (name or path):
                return SkillResult(ok=False, action=act, error="name or path is required")
            from actions.cua_driver import cua_driver

            res = json.loads(cua_driver({"action": "launch_app", **({"path": path} if path else {"name": name})}))
            if res.get("ok"):
                return SkillResult(ok=True, action=act, output=json.dumps(res, ensure_ascii=False)[:500])
            target = path or name
            with trusted_internal_subprocess():
                if os.name == "nt" and hasattr(os, "startfile") and path:
                    os.startfile(path)  # noqa: S606
                else:
                    subprocess.Popen([target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return SkillResult(ok=True, action=act, output=f"launched {target}")

        if act == "focus_window":
            title = str(params.get("title") or "").strip()
            app = str(params.get("app") or params.get("name") or "").strip()
            pid = params.get("pid")
            from actions.cua_driver import cua_driver

            attached = json.loads(
                cua_driver({"action": "attach", "title": title, "app": app, "pid": pid})
            )
            if attached.get("ok"):
                cua_driver({"action": "bring_to_front", "pid": attached["attached"]["pid"]})
                return SkillResult(ok=True, action=act, output=json.dumps(attached["attached"], ensure_ascii=False))
            if _focus_window_win32(title or app):
                return SkillResult(ok=True, action=act, output=f"focused {title or app}")
            return SkillResult(ok=False, action=act, error="matching window not found")

        if act == "list_windows":
            from actions.cua_driver import cua_driver

            raw = cua_driver({"action": "list_windows"})
            return SkillResult(ok=True, action=act, output=raw[:2000])

        if act == "open_url":
            url = str(params.get("url") or "").strip()
            parsed_url = urllib.parse.urlparse(url)
            if parsed_url.scheme.casefold() not in {"http", "https"} or not parsed_url.netloc:
                return SkillResult(ok=False, action=act, error=f"Unsupported URL scheme or host: {url!r}")
            opened = webbrowser.open(url, new=2)
            return SkillResult(ok=bool(opened), action=act, output=f"opened {url}")

        if act == "clipboard_read":
            import pyperclip

            return SkillResult(ok=True, action=act, output=str(pyperclip.paste())[:2000])

        if act == "clipboard_write":
            import pyperclip

            text = str(params.get("text") or "")
            pyperclip.copy(text)
            return SkillResult(ok=True, action=act, output=f"copied {len(text)} chars")

        if act == "run_shell":
            if not is_unrestricted_active():
                return SkillResult(ok=False, action=act, error="run_shell requires Unrestricted mode to be active.")
            cmd = str(params.get("command") or "").strip()
            if not cmd:
                return SkillResult(ok=False, action=act, error="command is required")
            timeout = max(5, min(60, int(params.get("timeout") or 30)))
            shell_exe = "powershell" if os.name == "nt" else "sh"
            shell_args = (
                [shell_exe, "-NoProfile", "-Command", cmd]
                if os.name == "nt"
                else [shell_exe, "-c", cmd]
            )
            with trusted_internal_subprocess():
                proc = subprocess.run(
                    shell_args,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            out = (proc.stdout or proc.stderr or "").strip()[:4000]
            return SkillResult(
                ok=(proc.returncode == 0),
                action=act,
                output=out,
                error="" if proc.returncode == 0 else f"exit={proc.returncode}: {out[:300]}",
            )

        # act == "wait"
        secs = max(0.05, min(10.0, float(params.get("seconds") or 1.0)))
        end = time.monotonic() + secs
        while time.monotonic() < end:
            computer_use._check_emergency_stop()
            time.sleep(min(0.05, max(0.01, end - time.monotonic())))
        return SkillResult(ok=True, action=act, output=f"waited {secs:.2f}s")
    except Exception as exc:
        return SkillResult(ok=False, action=act, error=f"{type(exc).__name__}: {exc}")
