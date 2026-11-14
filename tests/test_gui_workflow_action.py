import json
from pathlib import Path

import pytest

from actions import gui_workflow
from core.audit_log import AuditLog
from core.cancel_signal import CancelSignal, CommandCancelled
from core.gui_workflows import GUIWorkflowRecorder


def _saved_workflow(tmp_path):
    recorder = GUIWorkflowRecorder(
        tmp_path / "workflows.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )
    recorder.start("routine", "Notepad", "notepad.exe", consent=True)
    recorder.record_click("Notepad", "notepad.exe", "Save")
    recorder.record_click("Notepad", "notepad.exe", "Close")
    recorder.stop()
    recorder.review("routine")
    recorder.save("routine")
    return recorder


def test_workflow_action_is_disabled_without_both_flags(monkeypatch):
    monkeypatch.delenv(gui_workflow.FEATURE_FLAG, raising=False)
    monkeypatch.delenv("JARVIS_GUI_AUTOMATION", raising=False)
    monkeypatch.setattr(
        gui_workflow,
        "get_default_recorder",
        lambda: pytest.fail("disabled workflow action must not access the store"),
    )

    result = json.loads(gui_workflow.run({"action": "list"}))

    assert result["ok"] is False
    assert result["error"] == "disabled"


def test_workflow_action_requires_gui_automation_flag(monkeypatch):
    monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    monkeypatch.delenv("JARVIS_GUI_AUTOMATION", raising=False)
    monkeypatch.setattr(
        gui_workflow,
        "get_default_recorder",
        lambda: pytest.fail("workflow must not access the store without GUI opt-in"),
    )

    result = json.loads(gui_workflow.run({"action": "list"}))

    assert result["error"] == "gui_automation_disabled"


def test_start_validates_window_and_requires_consent(monkeypatch, tmp_path):
    recorder = GUIWorkflowRecorder(
        tmp_path / "workflows.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )
    monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    monkeypatch.setattr(gui_workflow, "get_default_recorder", lambda: recorder)

    class Observer:
        def __init__(self, *, window_title):
            assert window_title == "Notepad"

        def validate_active_window(self):
            return {
                "window_title": "Notepad",
                "actual_title": "Untitled - Notepad",
                "process": "notepad.exe",
            }

    monkeypatch.setattr(gui_workflow, "GUIObserver", Observer)

    with pytest.raises(PermissionError, match="consenso"):
        gui_workflow.run({
            "action": "start",
            "name": "routine",
            "window_title": "Notepad",
            "consent": False,
        })

    result = json.loads(gui_workflow.run({
        "action": "start",
        "name": "routine",
        "window_title": "Notepad",
        "consent": True,
    }))

    assert result["ok"] is True
    assert result["active"] is True
    assert result["window_title"] == "Notepad"
    assert recorder.status()["active"] is True


@pytest.mark.parametrize("enabled", [False, True])
def test_workflow_action_discovery_obeys_feature_flag(monkeypatch, enabled):
    from core.action_loader import discover_actions

    if enabled:
        monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    else:
        monkeypatch.delenv(gui_workflow.FEATURE_FLAG, raising=False)
    registry = discover_actions(
        Path(gui_workflow.__file__).resolve().parent,
        logger=lambda _message: None,
    )

    assert registry.has("gui_workflow") is enabled
    if enabled:
        assert registry.risk_class("gui_workflow") == "write"


def test_replay_pauses_on_ambiguous_or_missing_step(monkeypatch, tmp_path):
    recorder = _saved_workflow(tmp_path)
    monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    monkeypatch.setattr(gui_workflow, "get_default_recorder", lambda: recorder)
    monkeypatch.setattr(gui_workflow.computer_use, "emergency_stop_triggered", lambda: False)
    calls = []

    class Observer:
        def __init__(self, *, window_title, expected_process):
            assert window_title == "Notepad"
            assert expected_process == "notepad.exe"

        def verify_click(self, target):
            calls.append(target)
            if target == "Close":
                return {
                    "ok": False,
                    "clicked": False,
                    "error": "ambiguous",
                    "message": "Elemento ambiguo, nessun click eseguito",
                }
            return {"ok": True, "clicked": True}

    monkeypatch.setattr(gui_workflow, "GUIObserver", Observer)

    result = json.loads(gui_workflow.run({"action": "replay", "name": "routine"}))

    assert result == {
        "ok": False,
        "error": "replay_paused",
        "completed": 1,
        "failed_target": "Close",
        "message": "Elemento ambiguo, nessun click eseguito",
    }
    assert calls == ["Save", "Close"]


def test_replay_observes_cancellation_before_any_click(monkeypatch, tmp_path):
    recorder = _saved_workflow(tmp_path)
    monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    monkeypatch.setattr(gui_workflow, "get_default_recorder", lambda: recorder)
    monkeypatch.setattr(gui_workflow.computer_use, "emergency_stop_triggered", lambda: False)
    monkeypatch.setattr(
        gui_workflow,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("cancelled replay must not touch the GUI"),
    )
    cancel_signal = CancelSignal()
    cancel_signal.cancel("test stop")

    with pytest.raises(CommandCancelled, match="test stop"):
        gui_workflow.run(
            {"action": "replay", "name": "routine"},
            cancel_signal=cancel_signal,
        )


def test_emergency_stop_stops_replay_before_next_click(monkeypatch, tmp_path):
    recorder = _saved_workflow(tmp_path)
    monkeypatch.setenv(gui_workflow.FEATURE_FLAG, "1")
    monkeypatch.setenv("JARVIS_GUI_AUTOMATION", "1")
    monkeypatch.setattr(gui_workflow, "get_default_recorder", lambda: recorder)
    monkeypatch.setattr(gui_workflow.computer_use, "emergency_stop_triggered", lambda: True)
    monkeypatch.setattr(
        gui_workflow,
        "GUIObserver",
        lambda **_kwargs: pytest.fail("stopped replay must not touch the GUI"),
    )

    result = json.loads(gui_workflow.run({"action": "replay", "name": "routine"}))

    assert result["ok"] is False
    assert result["error"] == "stopped"
    assert result["completed"] == 0
