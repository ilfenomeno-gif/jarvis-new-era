from __future__ import annotations

import json
import threading
import time

import pytest

from core import screen_vision
from core.screen_vision import ScreenVision, classify_screen_text
from plugins import screen_vision as vision_plugin

TRACEBACK = "File \"app.py\", line 3\nTraceback (most recent call last):\nValueError: invalid literal for int() with base 10: 'x'"


class Frame:
    def __init__(self, tag):
        self.tag = tag

    def tobytes(self):
        return self.tag.encode()


def _words(text):
    return [{"text": w, "top": 12 * i, "left": j * 10} for i, line in enumerate(text.split("\n"))
            for j, w in enumerate(line.split())]


def _vision(frames, sent, **kwargs):
    screens = iter(frames)
    current = {}

    def capture():
        current["text"] = next(screens)
        return Frame(current["text"]), {"left": 0}

    return ScreenVision(lambda event: sent.append(event) or True, capture=capture,
                        ocr=lambda image=None, monitor=None: _words(current["text"]), stop_check=lambda: False, **kwargs)


# --------------------------------------------------------------------------- classification
@pytest.mark.parametrize("text, category", [
    (TRACEBACK, "python_traceback"),
    ("Chrome is not responding. Wait or close", "crash_dialog"),
    ("npm ERR! code ELIFECYCLE", "build_failure"),
    ("This site: ERR_CONNECTION_REFUSED", "network_error"),
    ("Accesso negato alla cartella", "system_error"),
])
def test_visible_errors_are_classified(text, category):
    finding = classify_screen_text(text)
    assert finding is not None and finding.category == category


def test_calm_text_is_not_an_error():
    assert classify_screen_text("Welcome back! Your inbox has 3 new messages and no problems.") is None
    assert classify_screen_text("") is None


@pytest.mark.parametrize("text", [
    "Sign in\nPassword\nTraceback (most recent call last)",
    "Payment details: card number 4111\nValueError: bad",
    "Inserisci il codice OTP\nERR_CONNECTION_RESET",
])
def test_sensitive_screens_are_never_reported(text):
    assert classify_screen_text(text) is None


def test_excerpt_is_a_single_redacted_short_line():
    text = ("line one\nRuntimeError: token ABCDEFGHIJKLMNOPQRSTUVWXYZ0123 failed in C:\\Users\\Tony\\secret.py "
            + "x" * 300 + "\nline three")
    finding = classify_screen_text(text)
    assert "ABCDEFGHIJ" not in finding.excerpt and "Tony" not in finding.excerpt
    assert "\n" not in finding.excerpt and len(finding.excerpt) <= screen_vision.EXCERPT_CHARS
    assert "line one" not in finding.excerpt and "line three" not in finding.excerpt


# --------------------------------------------------------------------------- scanning
def test_scan_reports_an_error_once_and_respects_the_cooldown():
    sent = []
    vision = _vision([TRACEBACK, "all quiet", TRACEBACK], sent, cooldown=600)
    first = vision.scan_once()
    assert first is not None and first.kind == "screen_error" and "errore Python" in first.detail
    assert vision.scan_once() is None
    assert vision.scan_once() is None  # same error again, still inside the cooldown
    assert len(sent) == 1


def test_identical_frames_are_not_reprocessed():
    sent, calls = [], []
    frame = Frame("static")
    vision = ScreenVision(lambda e: sent.append(e) or True, capture=lambda: (frame, {}),
                          ocr=lambda image=None, monitor=None: calls.append(1) or _words("quiet"), stop_check=lambda: False)
    for _ in range(4):
        vision.scan_once()
    assert len(calls) == 1 and vision.scans == 4


def test_hourly_cap_and_failed_dispatch():
    sent = []
    errors = [f"Fatal error code {chr(97 + i)}{chr(110 + i)}" for i in range(5)]
    vision = _vision(errors, sent, max_per_hour=2, cooldown=0)
    results = [vision.scan_once() for _ in errors]
    assert len([r for r in results if r]) == 2 and len(sent) == 2

    refused = ScreenVision(lambda e: False, capture=lambda: (Frame("a"), {}),
                           ocr=lambda image=None, monitor=None: _words(TRACEBACK), stop_check=lambda: False)
    assert refused.scan_once() is None and refused.reported == 0


def test_settings_are_validated():
    with pytest.raises(ValueError):
        ScreenVision(lambda e: True, interval=1)
    with pytest.raises(ValueError):
        ScreenVision(lambda e: True, max_minutes=0)
    with pytest.raises(ValueError):
        ScreenVision(lambda e: True, max_minutes=10_000)


def test_thread_stops_on_emergency_stop_and_on_request():
    stopped = []
    halted = threading.Event()
    vision = ScreenVision(lambda e: True, capture=lambda: (Frame("a"), {}), ocr=lambda image=None, monitor=None: [],
                          stop_check=halted.is_set, on_stop=stopped.append)
    assert vision.start() and vision.running and not vision.start()
    halted.set()
    for _ in range(100):
        if not vision.running:
            break
        time.sleep(0.05)
    assert not vision.running and stopped == ["emergency stop"]

    again = ScreenVision(lambda e: True, capture=lambda: (Frame("a"), {}), ocr=lambda image=None, monitor=None: [],
                         stop_check=lambda: False)
    again.start()
    again.stop()
    assert not again.running and again.stop_reason == "stopped by the user"


def test_time_limit_stops_the_watch():
    now = {"t": 0.0}
    vision = ScreenVision(lambda e: True, capture=lambda: (Frame("a"), {}), ocr=lambda image=None, monitor=None: [],
                          stop_check=lambda: False, clock=lambda: now["t"], max_minutes=1)
    vision.start()
    now["t"] = 61
    for _ in range(100):
        if not vision.running:
            break
        time.sleep(0.05)
    vision.stop()
    assert vision.stop_reason == "time limit reached"


# --------------------------------------------------------------------------- the tool
@pytest.fixture()
def clean_state(monkeypatch):
    monkeypatch.setattr(screen_vision, "_vision", None)
    monkeypatch.setattr(screen_vision, "_dispatcher", None)
    yield
    screen_vision.stop_vision()


def _tool(**params):
    return json.loads(vision_plugin.run(params))


def test_tool_needs_consent_and_a_ready_channel(clean_state, monkeypatch):
    assert _tool(action="start")["error"] == "explicit_consent_required"
    assert _tool(action="start", consent="yes")["error"] == "explicit_consent_required"
    assert "not ready" in _tool(action="start", consent=True)["error"]
    assert _tool(action="status")["running"] is False
    assert _tool(action="stop")["ok"] and _tool(action="bogus")["ok"] is False


def test_tool_start_status_stop(clean_state, monkeypatch):
    sent = []
    screen_vision.set_dispatcher(lambda event: sent.append(event) or True)
    monkeypatch.setattr(screen_vision, "ocr_available", lambda: (True, ""))
    monkeypatch.setattr(screen_vision, "_default_capture", lambda: (Frame("x"), {}))
    monkeypatch.setattr(screen_vision, "_default_ocr", lambda image=None, monitor=None: _words(TRACEBACK))
    monkeypatch.setattr(screen_vision, "_emergency_stop", lambda: False)
    started = _tool(action="start", consent=True, interval_seconds=5, max_minutes=2)
    assert started["ok"] and started["running"] and "locale" in started["message"]
    assert _tool(action="start", consent=True)["already_running"] is True
    for _ in range(100):
        if sent:
            break
        time.sleep(0.05)
    assert sent and sent[0].kind == "screen_error"
    assert _tool(action="status")["running"] is True
    assert _tool(action="stop")["running"] is False
    assert _tool(action="start", consent=True, interval_seconds=1)["ok"] is False


def test_start_reports_missing_ocr(clean_state, monkeypatch):
    screen_vision.set_dispatcher(lambda event: True)
    monkeypatch.setattr(screen_vision, "ocr_available", lambda: (False, "Tesseract not found"))
    out = _tool(action="start", consent=True)
    assert out["ok"] is False and "Tesseract" in out["error"]


def test_swarm_policy_requires_consent_before_watching():
    import main

    assert "screen_vision" in main.SWARM_POLICY and "consent=true" in main.SWARM_POLICY


# --------------------------------------------------------------------------- hardening (real OCR schema)
def _real_words(lines):
    """Words shaped exactly like core.computer_use.ocr_screen output: x/y/width/height, no top/left."""
    words = []
    for row, line in enumerate(lines):
        x = 40
        for word in line.split():
            words.append({"text": word, "confidence": 90.0, "x": x, "y": 100 + row * 34 + (row % 2) * 3,
                          "width": 9 * len(word), "height": 22})
            x += 9 * len(word) + 12
    return words


def test_ocr_text_rebuilds_lines_from_the_real_ocr_schema():
    words = _real_words(["Traceback (most recent call last):", "  File x.py line 1", "SyntaxError: invalid syntax"])
    words.reverse()
    text = screen_vision._ocr_text(words)
    assert text.split("\n") == ["Traceback (most recent call last):", "File x.py line 1", "SyntaxError: invalid syntax"]
    finding = classify_screen_text(screen_vision._ocr_text(_real_words(["ok", "A fatal error occurred", "bye"])))
    assert finding is not None and finding.excerpt == "A fatal error occurred"


def test_finding_key_survives_ocr_noise_and_digits():
    a = screen_vision.Finding("python_traceback", "ValueError: invalid literal for int() with base 10: 'x'")
    b = screen_vision.Finding("python_traceback", "ValueError: invalid literal for int() with base 10: 'x' |")
    c = screen_vision.Finding("python_traceback", "ValueError: invalid literal for int() with base 16: 'x'")
    assert a.key == b.key == c.key
    assert a.key != screen_vision.Finding("python_traceback", "KeyError: 'name'").key


def test_real_pipeline_cooldown_holds_when_ocr_text_wobbles():
    sent = []
    frames = iter(["ValueError: bad input 'x'", "ValueError: bad input 'x' ;", "ValueError: bad input 'x' ."])
    current = {}

    def capture():
        current["t"] = next(frames)
        return Frame(current["t"]), {"left": 0}

    vision = ScreenVision(lambda e: sent.append(e) or True, capture=capture,
                          ocr=lambda image=None, monitor=None: _real_words([current["t"]]),
                          stop_check=lambda: False, cooldown=600)
    for _ in range(3):
        vision.scan_once()
    assert len(sent) == 1


def test_own_alert_on_screen_does_not_retrigger():
    own = "Sullo schermo vedo un errore Python: «ValueError: bad»."
    assert classify_screen_text(own) is None
    assert classify_screen_text(own + "\nreal crash: Traceback (most recent call last)") is not None


def test_big_frames_are_downscaled_before_ocr_and_small_ones_are_not():
    from PIL import Image

    big = screen_vision._fit_frame(Image.new("RGB", (3840, 2160)))
    assert big.width == screen_vision.MAX_FRAME_WIDTH and big.height == round(2160 * big.width / 3840)
    small = Image.new("RGB", (1280, 720))
    assert screen_vision._fit_frame(small) is small
    assert screen_vision._fit_frame(Frame("not an image")).tag == "not an image"


def test_default_ocr_has_a_deadline_and_a_roomy_word_budget(monkeypatch):
    from core import computer_use

    seen = {}
    monkeypatch.setattr(computer_use, "ocr_screen", lambda **kw: seen.update(kw) or [])
    screen_vision._default_ocr(image=object(), monitor={"left": 0, "top": 0})
    assert seen["timeout"] == screen_vision.OCR_TIMEOUT and seen["max_words"] == screen_vision.OCR_MAX_WORDS
    assert screen_vision.OCR_MAX_WORDS > computer_use.MAX_OCR_WORDS


def test_ocr_screen_honours_max_words_and_timeout(monkeypatch):
    import sys
    from types import ModuleType

    from core import computer_use

    n = 50
    calls = {}
    fake = ModuleType("pytesseract")
    fake.Output = type("Output", (), {"DICT": "dict"})
    fake.TesseractNotFoundError = type("TesseractNotFoundError", (Exception,), {})

    def image_to_data(image, **kw):
        calls.update(kw)
        return {"text": [f"w{i}" for i in range(n)], "conf": ["90"] * n, "left": ["1"] * n, "top": ["1"] * n,
                "width": ["5"] * n, "height": ["5"] * n}

    fake.image_to_data = image_to_data
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    out = computer_use.ocr_screen(image=object(), monitor={"left": 0, "top": 0}, max_words=10, timeout=7)
    assert len(out) == 10 and calls["timeout"] == 7
    assert len(computer_use.ocr_screen(image=object(), monitor={"left": 0, "top": 0})) == n
