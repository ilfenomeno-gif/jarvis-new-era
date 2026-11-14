import json

import pytest

from actions import gui_screen_watchdog


def test_watchdog_action_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv(gui_screen_watchdog.FEATURE_FLAG, raising=False)
    monkeypatch.setattr(
        gui_screen_watchdog,
        "ScreenWatchdog",
        lambda *_args, **_kwargs: pytest.fail("disabled watchdog must not start"),
    )

    result = json.loads(gui_screen_watchdog.run({
        "window_title": "Notepad",
        "consent": True,
    }))

    assert result["error"] == "disabled"


def test_watchdog_action_requires_explicit_consent(monkeypatch):
    monkeypatch.setenv(gui_screen_watchdog.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        gui_screen_watchdog,
        "ScreenWatchdog",
        lambda *_args, **_kwargs: pytest.fail("unconsented watchdog must not start"),
    )

    result = json.loads(gui_screen_watchdog.run({
        "window_title": "Notepad",
        "consent": False,
    }))

    assert result == {"ok": False, "error": "explicit_consent_required"}


def test_watchdog_action_forwards_limits_and_cancellation(monkeypatch):
    monkeypatch.setenv(gui_screen_watchdog.FEATURE_FLAG, "1")
    calls = []

    class Watchdog:
        def __init__(
            self,
            title,
            *,
            duration_seconds,
            poll_interval_seconds,
        ):
            calls.append((title, duration_seconds, poll_interval_seconds))

        def run(self, cancel_signal=None):
            calls.append(cancel_signal)
            return {"ok": False, "state": "payment_screen_stop"}

    monkeypatch.setattr(gui_screen_watchdog, "ScreenWatchdog", Watchdog)
    signal = object()

    result = json.loads(gui_screen_watchdog.run(
        {
            "window_title": "Notepad",
            "consent": True,
            "duration_seconds": 30,
            "poll_interval_seconds": 1,
        },
        cancel_signal=signal,
    ))

    assert result == {"ok": False, "state": "payment_screen_stop"}
    assert calls == [("Notepad", 30, 1), signal]


def test_watchdog_action_requires_boolean_consent(monkeypatch):
    monkeypatch.setenv(gui_screen_watchdog.FEATURE_FLAG, "1")

    with pytest.raises(ValueError, match="consent deve essere booleano"):
        gui_screen_watchdog.run({
            "window_title": "Notepad",
            "consent": "yes",
        })
