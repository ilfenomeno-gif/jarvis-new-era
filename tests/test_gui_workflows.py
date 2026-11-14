import json
from types import SimpleNamespace

import pytest

import core.gui_workflows as workflow_module
from core.audit_log import AuditLog
from core.gui_observer import GUIObserver
from core.gui_workflows import MAX_WORKFLOW_STEPS, GUIWorkflowRecorder


@pytest.fixture(autouse=True)
def disable_gui_workflow_recording_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_GUI_WORKFLOWS", raising=False)


def _allowlist(path):
    path.write_text('{"Notepad": ["notepad.exe"]}', encoding="utf-8")
    return path


def _control(name):
    return {
        "name": name,
        "control_type": "Button",
        "enabled": True,
        "x": 1,
        "y": 2,
        "width": 20,
        "height": 10,
    }


def test_recording_requires_explicit_consent(tmp_path):
    recorder = GUIWorkflowRecorder(
        tmp_path / "workflows.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )

    with pytest.raises(PermissionError, match="consenso"):
        recorder.start(
            "routine",
            "Notepad",
            "notepad.exe",
            consent=False,
        )

    assert recorder.status() == {"active": False, "drafts": []}


def test_recording_stops_at_the_bounded_step_limit(tmp_path):
    recorder = GUIWorkflowRecorder(
        tmp_path / "workflows.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )
    recorder.start("routine", "Notepad", "notepad.exe", consent=True)

    for index in range(MAX_WORKFLOW_STEPS):
        assert recorder.record_click(
            "Notepad",
            "notepad.exe",
            f"Button {index}",
        )

    status = recorder.status()

    assert status["active"] is False
    assert status["drafts"] == [{
        "name": "routine",
        "steps": MAX_WORKFLOW_STEPS,
        "stop_reason": "step_limit",
    }]


def test_workflow_requires_review_and_redacts_sensitive_controls(tmp_path):
    path = tmp_path / "workflows.json"
    recorder = GUIWorkflowRecorder(
        path,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )
    recorder.start("routine", "Notepad", "notepad.exe", consent=True)

    assert not recorder.record_click("Calc", "calc.exe", "Save")
    assert not recorder.record_click("Notepad", "notepad.exe", "Password")
    assert recorder.record_click("Notepad", "notepad.exe", "Save")
    stopped = recorder.stop()

    assert stopped["active"] is False
    assert stopped["steps"] == 1
    assert stopped["redacted_count"] == 1
    assert not path.exists()
    with pytest.raises(PermissionError, match="Esaminare"):
        recorder.save("routine")

    reviewed = recorder.review("routine")
    assert reviewed["reviewed"] is True
    assert reviewed["steps"] == [{"action": "click", "target": "Save"}]
    saved = recorder.save("routine")
    assert saved["steps"] == 1
    persisted = path.read_text(encoding="utf-8")
    assert "Password" not in persisted
    assert recorder.get_saved("routine")["steps"] == [
        {"action": "click", "target": "Save"}
    ]


def test_gui_observer_records_only_sanitized_clicks(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_GUI_WORKFLOWS", "1")
    recorder = GUIWorkflowRecorder(
        tmp_path / "workflows.json",
        audit_log=AuditLog(tmp_path / "workflow-audit.jsonl"),
    )
    monkeypatch.setattr(workflow_module, "_DEFAULT_RECORDER", recorder)
    recorder.start("routine", "Notepad", "notepad.exe", consent=True)

    tree = {
        "hwnd": 17,
        "title": "Untitled - Notepad",
        "process": "notepad.exe",
        "controls": [_control("Password")],
    }
    observer_audit = AuditLog(tmp_path / "observer-audit.jsonl")
    observer = GUIObserver(
        "Notepad",
        allowlist_path=_allowlist(tmp_path / "allowlist.json"),
        audit_log=observer_audit,
        computer_use_api=SimpleNamespace(
            active_window_tree=lambda **_kwargs: tree.copy()
        ),
        clicker=lambda *_args: "clicked",
        capture=lambda: (b"fixture", "image/png"),
        analyzer=lambda *_args: "Password field is visible.",
    )

    result = observer.verify_click("Password")
    draft = recorder.stop()
    reviewed = recorder.review("routine")

    assert result["ok"] is True
    assert draft["steps"] == 0
    assert draft["redacted_count"] == 1
    assert reviewed["steps"] == []
    assert not (tmp_path / "workflows.json").exists()
    assert all(
        entry["arguments"]["target"] == "[REDACTED_FIELD]"
        for entry in observer_audit.entries()
    )


def test_workflow_store_rejects_sensitive_or_unknown_steps(tmp_path):
    path = tmp_path / "workflows.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "workflows": [{
                "name": "routine",
                "window_title": "Notepad",
                "process": "notepad.exe",
                "recorded_at": "2026-01-01T00:00:00+00:00",
                "steps": [{"action": "type", "text": "secret"}],
            }],
        }),
        encoding="utf-8",
    )
    recorder = GUIWorkflowRecorder(path, audit_log=AuditLog(tmp_path / "audit.jsonl"))

    with pytest.raises(RuntimeError, match="passo non valido"):
        recorder.get_saved("routine")
