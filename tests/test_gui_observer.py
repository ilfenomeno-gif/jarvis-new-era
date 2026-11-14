import json
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.gui_observer import GUIObserver


@pytest.fixture(autouse=True)
def disable_gui_workflow_recording_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_GUI_WORKFLOWS", raising=False)


def _control(name="Save", control_type="Button", enabled=True):
    return {
        "name": name,
        "control_type": control_type,
        "enabled": enabled,
        "x": 10,
        "y": 20,
        "width": 80,
        "height": 30,
    }


def _allowlist(path):
    path.write_text(
        json.dumps({"Notepad": ["notepad.exe"]}),
        encoding="utf-8",
    )
    return path


def _observer(tmp_path, *, controls=None, title="Untitled - Notepad", **kwargs):
    allowlist = tmp_path / "gui_allowlist.json"
    allowlist.write_text(
        json.dumps({
            "Notepad": ["notepad.exe"],
            "Calc": ["calculatorapp.exe", "calc.exe"],
        }),
        encoding="utf-8",
    )
    tree = {
        "hwnd": 17,
        "title": title,
        "process": "notepad.exe",
        "controls": [_control()] if controls is None else controls,
    }
    computer_use = SimpleNamespace(
        active_window_tree=lambda **_kwargs: tree.copy()
    )
    return GUIObserver(
        window_title="Notepad",
        allowlist_path=allowlist,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        computer_use_api=computer_use,
        clicker=kwargs.get("clicker", lambda *_args: "clicked"),
        capture=kwargs.get("capture", lambda: (b"image-bytes", "image/png")),
        analyzer=kwargs.get("analyzer", lambda _image, _mime: "Save dialog is visible."),
    )


def test_observe_state_captures_and_analyzes_only_allowlisted_window(tmp_path):
    calls = []
    observer = _observer(
        tmp_path,
        capture=lambda: calls.append("capture") or (b"fixture", "image/png"),
        analyzer=lambda image, mime: calls.append((image, mime)) or "Notepad is open.",
    )

    result = observer.observe_state("Notepad")

    assert result == {
        "ok": True,
        "window_title": "Untitled - Notepad",
        "process": "notepad.exe",
        "state": "Notepad is open.",
        "visible_control_count": 1,
    }
    assert calls == ["capture", (b"fixture", "image/png")]


def test_observation_rejects_non_allowlisted_window_before_capture(tmp_path):
    calls = []
    observer = _observer(
        tmp_path,
        title="Settings",
        capture=lambda: calls.append("capture") or (b"fixture", "image/png"),
        analyzer=lambda *_args: pytest.fail("unallowlisted image must not be analyzed"),
    )

    with pytest.raises(PermissionError, match="non corrisponde"):
        observer.observe_state("Notepad")
    assert calls == []


def test_calc_uses_its_scoped_process_allowlist(tmp_path):
    calls = []
    clicks = []
    tree = {
        "hwnd": 23,
        "title": "Calculator",
        "process": "calculatorapp.exe",
        "controls": [_control()],
    }

    def active_window_tree(**kwargs):
        calls.append(kwargs["process_allowlist"])
        return tree.copy()

    def click_uia_text(target, hwnd, **kwargs):
        clicks.append((target, hwnd, kwargs))
        return "clicked"

    observer = GUIObserver(
        "Calc",
        allowlist_path=tmp_path / "allowlist.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        computer_use_api=SimpleNamespace(
            active_window_tree=active_window_tree,
            click_uia_text=click_uia_text,
        ),
        capture=lambda: (b"fixture", "image/png"),
        analyzer=lambda *_args: "Calculator is open.",
    )
    (tmp_path / "allowlist.json").write_text(
        json.dumps({"Notepad": ["notepad.exe"], "Calc": ["calculatorapp.exe", "calc.exe"]}),
        encoding="utf-8",
    )

    result = observer.verify_click("Save")

    assert result["ok"] is True
    assert calls == [
        frozenset({"calculatorapp.exe", "calc.exe"}),
        frozenset({"calculatorapp.exe", "calc.exe"}),
        frozenset({"calculatorapp.exe", "calc.exe"}),
    ]
    assert clicks == [(
        "Save",
        23,
        {
            "process_name": "calculatorapp.exe",
            "process_allowlist": frozenset({"calculatorapp.exe", "calc.exe"}),
        },
    )]


def test_dry_run_verifies_unique_visible_control_without_click(tmp_path):
    clicks = []
    observer = _observer(tmp_path, clicker=lambda *args: clicks.append(args))

    result = observer.verify_click("pulsante Save", dry_run=True)

    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["clicked"] is False
    assert result["target"] == "Save"
    assert clicks == []
    assert observer.audit_log.entries()[0]["outcome"] == "dry_run"


def test_unnamed_control_does_not_hide_a_unique_target(tmp_path):
    observer = _observer(
        tmp_path,
        controls=[_control(name=""), _control()],
    )

    result = observer.verify_click("Save", dry_run=True)

    assert result["ok"] is True
    assert result["target"] == "Save"


def test_verify_click_can_resolve_the_active_allowlisted_window(tmp_path):
    observer = _observer(tmp_path)
    observer.window_title = None

    result = observer.verify_click("Save", dry_run=True)

    assert result["ok"] is True
    assert result["window_title"] == "Untitled - Notepad"


@pytest.mark.parametrize(
    ("controls", "expected_error", "message"),
    [
        ([], "not_found", "Elemento non trovato, nessun click eseguito"),
        (
            [_control(), _control()],
            "ambiguous",
            "Elemento ambiguo, nessun click eseguito",
        ),
    ],
)
def test_missing_or_ambiguous_control_never_clicks(
    tmp_path, controls, expected_error, message
):
    clicks = []
    observer = _observer(tmp_path, controls=controls, clicker=lambda *args: clicks.append(args))

    result = observer.verify_click("Save")

    assert result["ok"] is False
    assert result["clicked"] is False
    assert result["error"] == expected_error
    assert result["message"] == message
    assert clicks == []
    assert observer.audit_log.entries()[0]["outcome"] == (
        "rejected_ambiguous" if expected_error == "ambiguous" else "rejected_not_found"
    )


def test_click_from_non_allowlisted_window_is_rejected_and_audited(tmp_path):
    clicks = []
    observer = _observer(
        tmp_path,
        title="Settings",
        clicker=lambda *args: clicks.append(args),
    )

    result = observer.verify_click("Save")

    assert result["ok"] is False
    assert result["clicked"] is False
    assert result["error"] == "window_not_allowed"
    assert clicks == []
    assert observer.audit_log.entries()[0]["outcome"] == "rejected_window"


def test_replay_expected_process_mismatch_never_clicks(tmp_path):
    clicks = []
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(
        '{"Notepad": ["notepad.exe", "calc.exe"]}',
        encoding="utf-8",
    )
    tree = {
        "hwnd": 17,
        "title": "Untitled - Notepad",
        "process": "calc.exe",
        "controls": [_control()],
    }
    observer = GUIObserver(
        "Notepad",
        expected_process="notepad.exe",
        allowlist_path=allowlist,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        computer_use_api=SimpleNamespace(
            active_window_tree=lambda **_kwargs: tree.copy()
        ),
        clicker=lambda *args: clicks.append(args),
    )

    result = observer.verify_click("Save")

    assert result["ok"] is False
    assert result["clicked"] is False
    assert result["error"] == "window_not_allowed"
    assert clicks == []


def test_accessibility_controls_are_scoped_and_sensitive_labels_redacted(tmp_path):
    tree = {
        "hwnd": 17,
        "title": "Untitled - Notepad",
        "process": "notepad.exe",
        "controls": [
            _control("Save"),
            _control("Password"),
            _control("Document body", control_type="Text"),
        ],
    }
    observer = GUIObserver(
        "Notepad",
        allowlist_path=_allowlist(tmp_path / "allowlist.json"),
        computer_use_api=SimpleNamespace(
            active_window_tree=lambda **_kwargs: tree.copy()
        ),
    )

    result = observer.read_accessible_controls()

    assert result["controls"] == [
        {"name": "Save", "control_type": "button", "enabled": True},
        {
            "name": "[REDACTED_FIELD]",
            "control_type": "button",
            "enabled": True,
        },
    ]
    assert result["redacted_count"] == 1


@pytest.mark.parametrize("captured_process", ["notepad.exe", "calculatorapp.exe"])
def test_capture_validated_window_rejects_changed_window_identity(
    tmp_path, captured_process
):
    trees = [
        {
            "hwnd": 17,
            "title": "Untitled - Notepad",
            "process": "notepad.exe",
            "controls": [_control()],
        },
        {
            "hwnd": 18,
            "title": "Untitled - Notepad",
            "process": captured_process,
            "controls": [_control()],
        },
    ]
    computer_use = SimpleNamespace(
        active_window_tree=lambda **_kwargs: trees.pop(0),
        capture_active_window=lambda **_kwargs: (
            object(),
            {"left": 0, "top": 0, "width": 10, "height": 10},
            trees[0],
        ),
    )
    observer = GUIObserver(
        "Notepad",
        allowlist_path=_allowlist(tmp_path / "allowlist.json"),
        computer_use_api=computer_use,
    )

    with pytest.raises(PermissionError, match="cambiata durante la cattura"):
        observer.capture_validated_window()


def test_successful_click_is_rechecked_and_audited(tmp_path):
    clicks = []
    observer = _observer(
        tmp_path,
        clicker=lambda name, hwnd: clicks.append((name, hwnd)) or "clicked",
    )

    result = observer.verify_click("Save")

    assert result["ok"] is True
    assert result["clicked"] is True
    assert result["verification"]["state"] == "Save dialog is visible."
    assert clicks == [("Save", 17)]
    entries = observer.audit_log.entries()
    assert [entry["outcome"] for entry in entries] == [
        "requested",
        "clicked_unverified",
        "verified",
    ]
    assert all(entry["arguments"]["target"] == "Save" for entry in entries)
    assert all(entry["detail"].startswith("[F2]") for entry in entries)


def test_audit_failure_prevents_click(tmp_path):
    clicks = []
    observer = _observer(tmp_path, clicker=lambda *args: clicks.append(args))

    class BrokenAudit:
        def record(self, **_kwargs):
            raise OSError("audit unavailable")

    observer.audit_log = BrokenAudit()
    with pytest.raises(OSError, match="audit unavailable"):
        observer.verify_click("Save")

    assert clicks == []


def test_foreground_change_after_click_is_reported_as_unverified(tmp_path):
    trees = [
        {
            "hwnd": 17,
            "title": "Untitled - Notepad",
            "process": "notepad.exe",
            "controls": [_control()],
        },
        {
            "hwnd": 18,
            "title": "Untitled - Notepad",
            "process": "notepad.exe",
            "controls": [_control()],
        },
    ]
    computer_use = SimpleNamespace(
        active_window_tree=lambda **_kwargs: trees.pop(0)
    )
    observer = GUIObserver(
        "Notepad",
        allowlist_path=tmp_path / "allowlist.json",
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        computer_use_api=computer_use,
        clicker=lambda *_args: "clicked",
        capture=lambda: (b"fixture", "image/png"),
        analyzer=lambda *_args: pytest.fail("changed window must not be analyzed"),
    )
    (tmp_path / "allowlist.json").write_text(
        '{"Notepad": ["notepad.exe"]}',
        encoding="utf-8",
    )

    result = observer.verify_click("Save")

    assert result["ok"] is False
    assert result["clicked"] is True
    assert result["error"] == "post_click_verification_failed"
    assert [entry["outcome"] for entry in observer.audit_log.entries()] == [
        "requested",
        "clicked_unverified",
        "unverified",
    ]
