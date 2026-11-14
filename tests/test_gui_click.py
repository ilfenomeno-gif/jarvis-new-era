import json
from pathlib import Path

import pytest

from actions import gui_click


def test_gui_automation_is_off_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_GUI_AUTOMATION", raising=False)
    monkeypatch.setattr(
        gui_click,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("disabled GUI action must not observe or click"),
    )

    result = json.loads(gui_click.run({
        "window_title": "Notepad",
        "element_description": "Save",
    }))

    assert result == {
        "ok": False,
        "error": "disabled",
        "message": "Automazione GUI disabilitata.",
    }


def test_gui_click_validates_dry_run_type_before_observation(monkeypatch):
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    monkeypatch.setattr(
        gui_click,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("invalid arguments must be rejected first"),
    )

    with pytest.raises(ValueError, match="booleano"):
        gui_click.run({
            "window_title": "Notepad",
            "element_description": "Save",
            "dry_run": 1,
        })


@pytest.mark.parametrize(
    ("observer_result", "expected"),
    [
        (
            {
                "ok": False,
                "clicked": False,
                "error": "not_found",
                "message": "Elemento non trovato, nessun click eseguito",
            },
            "Elemento non trovato, nessun click eseguito",
        ),
        (
            {
                "ok": False,
                "clicked": False,
                "error": "ambiguous",
                "message": "Elemento ambiguo, nessun click eseguito",
            },
            "Elemento ambiguo, nessun click eseguito",
        ),
    ],
)
def test_gui_click_returns_fail_closed_observer_result(
    monkeypatch, observer_result, expected
):
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")

    class Observer:
        def __init__(self, *, window_title):
            assert window_title == "Notepad"

        def verify_click(self, target, *, dry_run=False):
            assert target == "Save" and not dry_run
            return observer_result

    monkeypatch.setattr(gui_click, "GUIObserver", Observer)

    assert gui_click.run({
        "window_title": "Notepad",
        "element_description": "Save",
    }) == expected


def test_gui_click_returns_verified_state_and_dry_run_never_claims_click(monkeypatch):
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    calls = []

    class Observer:
        def __init__(self, *, window_title):
            calls.append(("window", window_title))

        def verify_click(self, target, *, dry_run=False):
            calls.append(("verify", target, dry_run))
            if dry_run:
                return {
                    "ok": True,
                    "clicked": False,
                    "dry_run": True,
                    "window_title": "Untitled - Notepad",
                    "target": "Save",
                    "verification": "Elemento visibile e univoco.",
                }
            return {
                "ok": True,
                "clicked": True,
                "window_title": "Untitled - Notepad",
                "target": "Save",
                "verification": {"state": "Save dialog is visible."},
            }

    monkeypatch.setattr(gui_click, "GUIObserver", Observer)
    values = {"window_title": "Notepad", "element_description": "Save"}

    dry_run = gui_click.run({**values, "dry_run": True})
    assert "nessun click eseguito" in dry_run
    assert "clicked" not in dry_run
    result = json.loads(gui_click.run(values))
    assert result["clicked"] is True
    assert result["verification"]["state"] == "Save dialog is visible."
    assert calls == [
        ("window", "Notepad"),
        ("verify", "Save", True),
        ("window", "Notepad"),
        ("verify", "Save", False),
    ]


def test_tool_is_write_classified_for_existing_hud_gate():
    assert gui_click.TOOL["risk_class"] == "write"
    assert gui_click.TOOL["name"] == "gui_click"
    assert gui_click.FEATURE_FLAG == "JARVIS_GUI_AUTOMATION"


@pytest.mark.parametrize("enabled", [False, True])
def test_gui_click_discovery_obeys_feature_flag(monkeypatch, enabled):
    from core.action_loader import discover_actions

    if enabled:
        monkeypatch.setenv(gui_click.FEATURE_FLAG, "1")
    else:
        monkeypatch.delenv(gui_click.FEATURE_FLAG, raising=False)
    registry = discover_actions(
        Path(gui_click.__file__).resolve().parent,
        logger=lambda _message: None,
    )

    assert registry.has("gui_click") is enabled
    if enabled:
        assert registry.risk_class("gui_click") == "write"
