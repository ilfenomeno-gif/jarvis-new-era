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
