import json

import pytest

from actions import gui_accessibility_read


def test_accessibility_reader_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv(gui_accessibility_read.FEATURE_FLAG, raising=False)
    monkeypatch.setattr(
        gui_accessibility_read,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("disabled reader must not inspect a window"),
    )

    result = json.loads(gui_accessibility_read.run({
        "window_title": "Notepad",
        "consent": True,
    }))

    assert result["error"] == "disabled"


def test_accessibility_reader_requires_explicit_consent(monkeypatch):
    monkeypatch.setenv(gui_accessibility_read.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        gui_accessibility_read,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("unconsented reader must not inspect a window"),
    )

    result = json.loads(gui_accessibility_read.run({
        "window_title": "Notepad",
        "consent": False,
    }))

    assert result == {"ok": False, "error": "explicit_consent_required"}


def test_accessibility_reader_returns_only_observed_controls(monkeypatch):
    monkeypatch.setenv(gui_accessibility_read.FEATURE_FLAG, "1")

    class Observer:
        def __init__(self, *, window_title):
            assert window_title == "Notepad"

        def read_accessible_controls(self):
            return {
                "ok": True,
                "window_title": "Untitled - Notepad",
                "process": "notepad.exe",
                "controls": [
                    {"name": "Save", "control_type": "button", "enabled": True}
                ],
                "redacted_count": 1,
            }

    monkeypatch.setattr(gui_accessibility_read, "GUIObserver", Observer)

    result = json.loads(gui_accessibility_read.run({
        "window_title": "Notepad",
        "consent": True,
    }))

    assert result["controls"] == [
        {"name": "Save", "control_type": "button", "enabled": True}
    ]
