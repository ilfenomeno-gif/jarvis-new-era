import json

import pytest

from actions import focus_mode


def test_focus_mode_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv(focus_mode.FEATURE_FLAG, raising=False)

    result = json.loads(focus_mode.run(
        {"mode": "on", "consent": True},
        focus_mode_controller=object(),
    ))

    assert result == {"ok": False, "error": "disabled"}


def test_focus_mode_requires_explicit_consent_to_activate(monkeypatch):
    monkeypatch.setenv(focus_mode.FEATURE_FLAG, "1")
    controller = object()

    result = json.loads(focus_mode.run(
        {"mode": "on", "consent": False},
        focus_mode_controller=controller,
    ))

    assert result == {"ok": False, "error": "explicit_consent_required"}


def test_focus_mode_activation_and_exit_are_reversible(monkeypatch):
    monkeypatch.setenv(focus_mode.FEATURE_FLAG, "1")
    calls = []

    class Controller:
        def activate(self, *, consent):
            calls.append(("on", consent))
            return {"ok": True, "active": True, "already_active": False}

        def deactivate(self):
            calls.append(("off",))
            return {"ok": True, "active": False, "already_inactive": False}

    controller = Controller()
    started = json.loads(focus_mode.run(
        {"mode": "on", "consent": True},
        focus_mode_controller=controller,
    ))
    monkeypatch.delenv(focus_mode.FEATURE_FLAG)
    stopped = json.loads(focus_mode.run(
        {"mode": "off"},
        focus_mode_controller=controller,
    ))

    assert started["active"] is True
    assert stopped["active"] is False
    assert calls == [("on", True), ("off",)]


def test_focus_mode_rejects_invalid_mode(monkeypatch):
    monkeypatch.setenv(focus_mode.FEATURE_FLAG, "1")

    with pytest.raises(ValueError, match="mode deve essere"):
        focus_mode.run({"mode": ["on"]}, focus_mode_controller=object())
