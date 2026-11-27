"""Tests for the built-in action registry."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.action_loader import (
    ActionRecord,
    ActionRegistry,
    _call_handler,
    discover_actions,
)


def test_local_private_and_focus_context_are_forwarded():
    private_display = object()
    focus_controller = object()

    def handler(
        parameters,
        show_private_local=None,
        focus_mode_controller=None,
    ):
        return show_private_local, focus_mode_controller

    assert _call_handler(
        handler,
        {},
        {
            "show_private_local": private_display,
            "focus_mode_controller": focus_controller,
        },
    ) == (private_display, focus_controller)


def _write_action(directory: Path, filename: str, name: str, result: str) -> None:
    (directory / filename).write_text(
        "def run(parameters, player=None, speak=None):\n"
        f"    return {result!r} + ':' + str(parameters['value']) + ':' + str(player)\n"
        "\n"
        "TOOL = {\n"
        f"    'name': {name!r},\n"
        "    'description': 'Test action',\n"
        "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
        "    'handler': run,\n"
        "}\n",
        encoding="utf-8",
    )


def test_discovery_registers_actions_and_rejects_reserved_or_duplicate_names(
    tmp_path, monkeypatch
):
    # Isolated test exercises direct ActionRegistry dispatch without keyed HUD approval.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    _write_action(actions_dir, "a_reserved.py", "protected", "reserved")
    _write_action(actions_dir, "b_first.py", "sample_action", "first")
    _write_action(actions_dir, "c_duplicate.py", "sample_action", "duplicate")
    messages: list[str] = []
    for module_name in (
        "actions.a_reserved",
        "actions.b_first",
        "actions.c_duplicate",
    ):
        monkeypatch.delitem(sys.modules, module_name, raising=False)

    registry = discover_actions(
        actions_dir,
        reserved_names={"protected"},
        logger=messages.append,
    )

    assert registry.names() == {"sample_action"}
    assert [item["name"] for item in registry.get_tool_declarations()] == [
        "sample_action"
    ]
    assert registry.run(
        "sample_action",
        {"value": 7},
        ctx={"player": "ui", "speak": "speech"},
    ) == "first:7:ui"
    assert any("collides with a reserved core tool" in message for message in messages)
    assert any("already used by action" in message for message in messages)


def test_destructive_actions_require_confirmation(tmp_path, monkeypatch):
    # Isolated test verifies inline destructive confirmation parameter when HUD gate is off.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    (actions_dir / "wipe.py").write_text(
        "def run(parameters):\n    return 'wiped'\n\n"
        "TOOL = {'name': 'wipe', 'description': 'x', 'risk_class': 'destructive',\n"
        "        'parameters': {'type': 'OBJECT', 'properties': {}}, 'handler': run}\n",
        encoding="utf-8",
    )
    (actions_dir / "bad.py").write_text(
        "TOOL = {'name': 'bad', 'description': 'x', 'risk_class': 'nope',\n"
        "        'handler': lambda parameters: ''}\n",
        encoding="utf-8",
    )
    for module_name in ("actions.wipe", "actions.bad"):
        monkeypatch.delitem(sys.modules, module_name, raising=False)

    registry = discover_actions(actions_dir, logger=lambda _m: None)

    assert registry.names() == {"wipe"}
    assert registry.risk_class("wipe") == "destructive"
    declared = registry.get_tool_declarations()[0]["parameters"]["properties"]
    assert "confirmed" in declared
    assert "confirmation" in registry.run("wipe", {})
    assert registry.run("wipe", {"confirmed": True}) == "wiped"


def test_bundled_actions_are_discovered(monkeypatch):
    for flag in (
        "JARVIS_LOCAL_RAG",
        "JARVIS_DAILY_BRIEFING",
        "JARVIS_FOCUS_MODE",
        "JARVIS_SCREEN_WATCHDOG",
        "JARVIS_ACCESSIBILITY_ASSISTANT",
    ):
        monkeypatch.delenv(flag, raising=False)
    registry = discover_actions(
        Path(__file__).resolve().parents[1] / "actions", logger=lambda _m: None
    )

    assert {
        "weather_report",
        "send_message",
        "reminder",
        "capture_and_analyze_screen",
    } <= registry.names()
    assert not {
        "local_rag_index",
        "local_rag_search",
        "local_rag_remove",
        "morning_briefing",
        "focus_mode",
        "gui_screen_watchdog",
        "gui_accessibility_read",
    } & registry.names()
    vision_tool = next(
        declaration
        for declaration in registry.get_tool_declarations()
        if declaration["name"] == "capture_and_analyze_screen"
    )
    assert "Gemini Vision" in vision_tool["description"]
    assert "without asking for confirmation" in vision_tool["description"]
    assert "question" in vision_tool["parameters"]["properties"]
    assert registry.risk_class("capture_and_analyze_screen") == "read"
    assert "confirmed" not in vision_tool["parameters"]["properties"]
    assert registry.risk_class("weather_report") == "read"


def test_discovery_can_install_missing_declared_dependency_and_retry(
    tmp_path, monkeypatch
):
    # Isolated test exercises missing-dependency recovery without keyed HUD approval.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    (actions_dir / "deferred_action.py").write_text(
        "import jarvis_test_dependency\n"
        "def run(parameters):\n    return jarvis_test_dependency.RESULT\n"
        "TOOL = {'name': 'deferred_action', 'description': 'test', "
        "'parameters': {'type': 'OBJECT', 'properties': {}}, 'handler': run}\n",
        encoding="utf-8",
    )
    dependency_module = tmp_path / "jarvis_test_dependency.py"
    monkeypatch.delitem(sys.modules, "actions.deferred_action", raising=False)
    monkeypatch.delitem(sys.modules, "jarvis_test_dependency", raising=False)
    requests = []

    def install_missing(exc):
        requests.append(exc.name)
        dependency_module.write_text("RESULT = 'loaded'\n", encoding="utf-8")
        monkeypatch.syspath_prepend(str(tmp_path))
        return True

    registry = discover_actions(
        actions_dir,
        logger=lambda _message: None,
        recover_missing_dependency=install_missing,
    )

    assert requests == ["jarvis_test_dependency"]
    assert registry.run("deferred_action", {}) == "loaded"


@pytest.fixture
def keyed_hud(monkeypatch):
    from core import confirm

    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown = []
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)
    yield confirm, shown
    with confirm._lock:
        pending = confirm._pending
        confirm._pending = None
    if pending and pending.timer:
        pending.timer.cancel()


@pytest.mark.parametrize(
    ("name", "risk", "parameters"),
    [
        ("kill_process", "destructive", {"reference": "opaque-process"}),
        ("restart_process", "destructive", {"reference": "opaque-process"}),
        ("fix_github_issue", "destructive", {"repo_name": "owner/repo", "issue_number": 42}),
        ("terminal_run", "write", {"command": "echo safe"}),
        ("terminal_exec", "write", {"command": "echo safe"}),
        ("computer_control", "write", {"action": "click", "x": 20, "y": 30}),
        ("export_note_to_file", "write", {"note_id": "note-1"}),
        ("delete_note", "destructive", {"note_id": "note-1"}),
        ("save_preference", "write", {"preference": "private phrase"}),
    ],
)
def test_task_hud_flag_gates_named_write_actions(
    name, risk, parameters, keyed_hud, monkeypatch, tmp_path,
):
    from core.audit_log import AuditLog

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    confirm, shown = keyed_hud
    effects, finished = [], threading.Event()

    def handler(parameters, **_context):
        effects.append(dict(parameters))
        finished.set()
        return "done"

    record = ActionRecord(
        name=name, handler=handler, valid=True, risk_class=risk,
    )
    registry = ActionRegistry(
        {name: record},
        lambda _message: None,
        audit_log=AuditLog(tmp_path / f"{name}.jsonl"),
        context_provider=lambda: "active-window-a",
    )
    result = (
        registry.run_external_action(name, parameters, handler)
        if name == "computer_control"
        else registry.run(name, parameters)
    )

    assert "[CONFIRMATION_PENDING]" in result
    assert effects == []
    assert shown[-1][1] == f"Approve action: {name}"
    assert len(shown[-1][2]) <= 300
    confirm.resolve(True, key=shown[-1][0])
    assert finished.wait(2)
    assert effects
    if name in {"terminal_run", "delete_note", "kill_process", "restart_process", "fix_github_issue"}:
        assert effects[0]["confirmed"] is True
    assert [entry["decision"] for entry in registry._audit_log.entries()] == [
        "request", "approved", "execution_started", "executed",
    ]
    assert "private phrase" not in (tmp_path / f"{name}.jsonl").read_text(encoding="utf-8")


def test_task_hud_approval_is_revoked_when_active_window_changes(
    keyed_hud, monkeypatch, tmp_path,
):
    from core.audit_log import AuditLog

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    confirm, shown = keyed_hud
    context = ["active-window-a"]
    effects = []
    audit = AuditLog(tmp_path / "audit.jsonl")
    registry = ActionRegistry(
        {
            "write_action": ActionRecord(
                name="write_action",
                handler=lambda parameters: effects.append(parameters),
                valid=True,
                risk_class="write",
            ),
        },
        lambda _message: None,
        audit_log=audit,
        context_provider=lambda: context[0],
    )

    assert "[CONFIRMATION_PENDING]" in registry.run("write_action", {"value": "safe"})
    context[0] = "active-window-b"
    confirm.resolve(True, key=shown[-1][0])
    deadline = time.monotonic() + 2
    while not any(e["decision"] == "context_changed" for e in audit.entries()):
        assert time.monotonic() < deadline
        time.sleep(0.01)

    assert effects == []
    assert [entry["decision"] for entry in audit.entries()] == [
        "request", "approved", "context_changed",
    ]


def test_task_hud_rejects_long_details_and_missing_context(
    keyed_hud, monkeypatch, tmp_path,
):
    from core.audit_log import AuditLog

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    confirm, shown = keyed_hud
    audit = AuditLog(tmp_path / "audit.jsonl")
    effects = []
    registry = ActionRegistry(
        {
            "save_preference": ActionRecord(
                name="save_preference",
                handler=lambda parameters: effects.append(parameters),
                valid=True,
                risk_class="write",
            ),
        },
        lambda _message: None,
        audit_log=audit,
        context_provider=lambda: "active-window-a",
    )

    assert "HUD limit" in registry.run(
        "save_preference", {"preference": "x" * 400},
    )
    assert shown == [] and effects == []
    assert [entry["decision"] for entry in audit.entries()] == ["request", "rejected"]
    assert "sensitive" in registry.run(
        "save_preference", {"password": "synthetic-secret"},
    ).lower()
    assert shown == [] and effects == []
    assert audit.entries()[-1]["decision"] == "rejected"

    missing_context = ActionRegistry(
        registry._actions,
        lambda _message: None,
        audit_log=audit,
        context_provider=lambda: None,
    )
    assert "context is unavailable" in missing_context.run(
        "save_preference", {"preference": "safe"},
    )
    assert shown == [] and effects == []
    assert audit.entries()[-1]["decision"] == "unavailable"


def test_static_ast_discovery_defers_module_import_until_execution(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    sentinel = tmp_path / "imported_eagerly.txt"
    (actions_dir / "lazy_sample.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(sentinel)!r}).write_text('loaded', encoding='utf-8')\n"
        "def run(parameters):\n"
        "    return f'ok:{parameters.get(\"v\")}'\n"
        "TOOL = {\n"
        "    'name': 'lazy_sample',\n"
        "    'description': 'Static AST action',\n"
        "    'risk_class': 'read',\n"
        "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
        "    'handler': run,\n"
        "}\n",
        encoding="utf-8",
    )
    monkeypatch.delitem(sys.modules, "actions.lazy_sample", raising=False)

    registry = discover_actions(actions_dir, logger=lambda _m: None)
    assert registry.has("lazy_sample")
    assert registry.dynamic_fallback_files == []
    assert not sentinel.exists()
    assert "actions.lazy_sample" not in sys.modules

    assert registry.run("lazy_sample", {"v": 42}) == "ok:42"
    assert sentinel.exists()
    assert "actions.lazy_sample" in sys.modules
    assert registry._actions["lazy_sample"]._loaded is True


def test_bundled_actions_dynamic_fallbacks_remain_bounded():
    registry = discover_actions(
        Path(__file__).resolve().parents[1] / "actions",
        logger=lambda _m: None,
    )
    assert len(registry.dynamic_fallback_files) <= 10
