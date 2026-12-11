"""Manual validation of Proactive Vision with the REAL screen capture and REAL Tesseract (no mocks).

Run from the repo root:  .venv\\Scripts\\python.exe tests\\manual_validation\\vision_real.py <scenario>
Scenarios: traceback | login | emergency | ratelimit | resolution
Each scenario prints one JSON object. Nothing is written to disk except the temp file the scenario opens.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core import computer_use  # noqa: E402
from core import screen_vision as sv  # noqa: E402

TRACEBACK = ('Traceback (most recent call last):\n  File "x.py", line 1, in <module>\n'
             'SyntaxError: invalid syntax\n')
LOGIN_HTML = """<html><body style="font-size:36px"><h1>Sign in</h1>
<p>Password: <input type="password"></p>
<pre>Traceback (most recent call last):
  File "x.py", line 1
SyntaxError: invalid syntax</pre></body></html>"""


def _real_pipeline(events: list, **kwargs) -> sv.ScreenVision:
    ready, why = sv.ocr_available()  # configures the Tesseract path exactly like start_vision does
    if not ready:
        raise SystemExit(f"OCR unavailable: {why}")

    def dispatch(event) -> bool:
        events.append({"kind": getattr(event, "kind", "?"), "detail": event.detail})
        return True

    return sv.ScreenVision(dispatch, **kwargs)


_TK = (
    "import sys, tkinter as tk\n"
    "r = tk.Tk(); r.attributes('-topmost', True); r.geometry('1100x400+60+60')\n"
    "t = tk.Text(r, font=('Consolas', 22)); t.insert('1.0', open(sys.argv[1], encoding='utf-8').read()); t.pack(fill='both', expand=True)\n"
    "r.after(60000, r.destroy); r.mainloop()\n"
)


def _show(text: str, suffix: str) -> subprocess.Popen | None:
    path = Path(tempfile.mkdtemp()) / f"vision_probe{suffix}"
    path.write_text(text, encoding="utf-8")
    if suffix == ".html":
        os.startfile(path)  # default browser
        return None
    # A topmost window: Notepad can reuse a minimised instance and never become visible.
    return subprocess.Popen([sys.executable, "-c", _TK, str(path)])


def scenario_traceback() -> dict:
    events: list = []
    vision = _real_pipeline(events, interval=5, max_minutes=0.5, cooldown=1)
    proc = _show(TRACEBACK, ".txt")
    time.sleep(2.5)
    started = time.perf_counter()
    vision.start()
    while vision.running and time.perf_counter() - started < 40:
        time.sleep(0.5)
    if proc:
        proc.terminate()
    return {"events": events, "status": vision.status(), "seconds": round(time.perf_counter() - started, 1)}


def scenario_login() -> dict:
    events: list = []
    vision = _real_pipeline(events, interval=5, max_minutes=0.4, cooldown=1)
    _real_pipeline([])  # configures Tesseract
    _show(LOGIN_HTML, ".html")
    time.sleep(6)
    image, monitor = computer_use.capture_screen()
    words = computer_use.ocr_screen(image=image, monitor=monitor)
    text = " ".join(w["text"] for w in words)
    started = time.perf_counter()
    vision.start()
    while vision.running and time.perf_counter() - started < 40:
        time.sleep(0.5)
    return {"events": events, "sensitive_detected": sv.is_sensitive(text), "ocr_words": len(words),
            "status": vision.status()}


def scenario_emergency() -> dict:
    events: list = []
    import keyboard

    computer_use.reset_emergency_stop()
    computer_use.arm_emergency_stop(keyboard)
    vision = _real_pipeline(events, interval=5, max_minutes=5)
    vision.start()
    time.sleep(1.5)
    t0 = time.perf_counter()
    keyboard.send("ctrl+alt+esc")
    time.sleep(0.5)
    hotkey_seen = computer_use.emergency_stop_triggered()  # synthetic keys often never reach a global hook
    if not hotkey_seen:
        t0 = time.perf_counter()
        computer_use.trigger_emergency_stop()  # the very latch the hotkey sets
    while vision.running and time.perf_counter() - t0 < 5:
        time.sleep(0.05)
    latency = round(time.perf_counter() - t0, 2)
    result = {"hotkey_reached_hook": hotkey_seen, "stopped": not vision.running, "latency_s": latency,
              "reason": vision.stop_reason}
    vision.stop()
    computer_use.stop_emergency_stop()
    computer_use.reset_emergency_stop()
    return result


def scenario_ratelimit() -> dict:
    """10 distinct errors in <60 s through the real Tesseract (rendered frames, not mocks of the OCR)."""
    from PIL import Image, ImageDraw, ImageFont

    errors = [f"Fatal error: module {name} crashed" for name in
              ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet")]
    frames = iter(errors)
    events: list = []

    def capture():
        img = Image.new("RGB", (1000, 120), "white")
        ImageDraw.Draw(img).text((20, 40), next(frames), fill="black",
                                 font=ImageFont.truetype("arial.ttf", 32))
        return img, {"left": 0, "top": 0, "width": 1000, "height": 120}

    vision = _real_pipeline(events, interval=5, cooldown=600, capture=capture)
    t0 = time.perf_counter()
    for _ in errors:
        vision.scan_once()
    return {"errors_shown": len(errors), "alerts": len(events), "seconds": round(time.perf_counter() - t0, 1),
            "max_per_hour": vision.max_per_hour, "details": [e["detail"] for e in events]}


def scenario_resolution() -> dict:
    """Real capture size and the time one real OCR pass takes on this monitor."""
    assert sv.ocr_available()[0]
    image, monitor = computer_use.capture_screen()
    t0 = time.perf_counter()
    words = computer_use.ocr_screen(image=image, monitor=monitor)
    return {"size": image.size, "ocr_seconds": round(time.perf_counter() - t0, 2), "words": len(words),
            "raw_bytes": len(image.tobytes()), "max_ocr_words": getattr(computer_use, "MAX_OCR_WORDS", None),
            "sample_keys": sorted(words[0]) if words else []}


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "resolution"
    print(json.dumps(globals()[f"scenario_{name}"](), ensure_ascii=False, default=str))
