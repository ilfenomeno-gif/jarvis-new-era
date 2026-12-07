"""Tests for opt-in Unrestricted Computer Use, Kill-Switch, CUA enhancements, Unified Loop & HUD."""
from __future__ import annotations

import json
import os

import pytest

from actions import cua_driver as cua
from core import computer_use
from core.action_loader import ActionRecord, ActionRegistry, _has_app_grant
from core.agent_os import AgentOS
from core.audit_log import AuditLog
from core.computer_backend_router import escalate_backend, select_backend
from core.unified_computer_loop import StepResult, UnifiedComputerLoop
from core.unrestricted_mode import (
    is_unrestricted_active,
    reset_unrestricted_controller,
    set_unrestricted,
    trigger_kill_switch,
)


@pytest.fixture(autouse=True)
def _isolate_unrestricted_state():
    reset_unrestricted_controller(load_persisted=False)
    computer_use.reset_emergency_stop()
    yield
    computer_use.reset_emergency_stop()
    reset_unrestricted_controller(load_persisted=False)


def test_unrestricted_controller_opt_in_and_kill_switch() -> None:
    assert is_unrestricted_active() is False

    # LLM/tool code cannot self-enable Unrestricted mode
    with pytest.raises(PermissionError):
        set_unrestricted(True, source="tool")
    with pytest.raises(PermissionError):
        set_unrestricted(True, source="llm")
    assert is_unrestricted_active() is False

    fired: list[str] = []
    from core.unrestricted_mode import get_unrestricted_controller

    unsub = get_unrestricted_controller().register_stop_hook(lambda r: fired.append(r))
    try:
        snap = set_unrestricted(True, source="hud")
        assert snap.enabled is True
        assert is_unrestricted_active() is True

        stopped = trigger_kill_switch(reason="ctrl_alt_esc")
        assert stopped.enabled is False
        assert stopped.emergency_stopped is True
        assert is_unrestricted_active() is False
        assert computer_use.emergency_stop_triggered() is True
        assert fired == ["ctrl_alt_esc"]
    finally:
        unsub()


def test_computer_use_allowlist_bypass_and_kill_switch(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "foreground_process", lambda: (4242, "blender.exe"))

    # Standard mode blocks non-allowlisted process
    with pytest.raises(PermissionError, match="blender.exe"):
        computer_use.require_allowed_foreground()

    # Unrestricted mode permits arbitrary software (Blender, OBS, Photoshop, etc.)
    set_unrestricted(True, source="hud")
    hwnd, proc = computer_use.require_allowed_foreground()
    assert (hwnd, proc) == (4242, "blender.exe")

    # Physical Kill-Switch immediately blocks even when Unrestricted was ON
    trigger_kill_switch("hud_stop")
    assert is_unrestricted_active() is False
    with pytest.raises(RuntimeError, match="Ctrl\\+Alt\\+Esc"):
        computer_use.require_allowed_foreground()


def test_action_registry_and_agent_os_unrestricted_bypass(tmp_path, monkeypatch) -> None:
    kernel = AgentOS(db_path=tmp_path / "agent_os.db")
    monkeypatch.setattr("core.action_loader._agent_os_kernel", lambda: kernel)
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    monkeypatch.setenv("JARVIS_AGENT_OS", "1")

    calls: list[dict] = []
    registry = ActionRegistry(
        {
            "cua_driver": ActionRecord(
                name="cua_driver",
                handler=lambda parameters=None, **_: calls.append(dict(parameters or {})) or "cua_ok",
                risk_class="write",
                valid=True,
            ),
            "computer_click": ActionRecord(
                name="computer_click",
                handler=lambda parameters=None, **_: calls.append(dict(parameters or {})) or "clicked",
                risk_class="write",
                valid=True,
            ),
        },
        logger=lambda _msg: None,
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    registry._audit_log = audit

    # Standard mode: AgentOS denies kill_app, and non-granted write requires HUD approval
    assert registry.run("cua_driver", {"action": "kill_app"}).startswith("[AGENT_OS_DENIED]")
    res_std = registry.run("computer_click", {"x": 10, "y": 20})
    assert "confirmation" in res_std.lower() or "window context" in res_std.lower() or "[CONFIRMATION_PENDING]" in res_std

    # Standard mode app grants now cover extended non-destructive CUA actions
    kernel.grant("cua_pid", 77)
    for act in ("double_click", "press_key", "scroll", "set_value", "bring_to_front"):
        assert _has_app_grant(kernel, "cua_driver", {"action": act, "pid": 77}) is True

    # Unrestricted ON: bypasses HUD confirmation + rate limit + deny_actions while logging audit
    set_unrestricted(True, source="hud")
    for idx in range(70):
        out = registry.run("cua_driver", {"action": "click", "x": idx, "y": 10}, ctx={"task_id": "t1", "step_id": str(idx)})
        assert out == "cua_ok"
    assert registry.run("computer_click", {"x": 10, "y": 20}, ctx={"task_id": "t1", "step_id": "71"}) == "clicked"
    assert len(calls) == 71

    entries = audit.entries()
    assert any(e.get("decision") == "unrestricted_auto" and e.get("action") == "computer_click" for e in entries)


def test_cua_driver_attach_direct_actions_and_uia_richness(monkeypatch) -> None:
    monkeypatch.setattr(cua, "find_driver", lambda: "fake-cua.exe")
    recorded_cmds: list[list[str]] = []

    def fake_run(exe: str, args: list[str], stdin=None, timeout=40):
        recorded_cmds.append(list(args))
        if args[:2] == ["call", "list_windows"]:
            return 0, json.dumps({
                "windows": [
                    {"pid": 510, "window_id": 8801, "title": "Untitled - Blender 4.2", "app_name": "blender.exe", "is_on_screen": True, "minimized": False, "z_index": 5},
                ]
            })
        if args[:2] == ["call", "get_window_state"]:
            return 0, json.dumps({
                "snapshot_id": "snap42",
                "pid": 510,
                "window_id": 8801,
                "window_title": "Untitled - Blender 4.2",
                "truncated": False,
                "tree_markdown": "[0] File\n[1] Render\n[2] Layout",
            })
        return 0, json.dumps({"ok": True, "tool": args[1] if len(args) > 1 else args[0]})

    monkeypatch.setattr(cua, "_run", fake_run)
    cua._ACTIVE.clear()

    attached = json.loads(cua.cua_driver({"action": "attach", "title": "Blender"}))
    assert attached["ok"] is True
    assert attached["attached"]["pid"] == 510
    assert cua.get_active_pid() == 510

    state_res = json.loads(cua.cua_driver({"action": "get_window_state"}))
    assert state_res["ok"] is True
    assert cua.is_window_uia_rich(state_res) is True
    assert cua.is_window_uia_rich({"tree_markdown": "[0] CanvasOnly"}) is False

    for act, extra in (
        ("double_click", {"element_index": 0}),
        ("scroll", {"direction": "down", "amount": 3}),
        ("set_value", {"element_index": 1, "value": "hello"}),
        ("bring_to_front", {}),
    ):
        res = json.loads(cua.cua_driver({"action": act, **extra}))
        assert res["ok"] is True
        assert res["tool"] == act


def test_computer_backend_router_tiers_and_escalation() -> None:
    assert select_backend(goal="run pytest in terminal").backend == "native_cli_ipc"
    assert select_backend(app_name="chrome.exe").backend == "browser_cdp"
    assert select_backend(app_name="blender.exe").backend == "vision_input"
    assert select_backend(app_name="notepad.exe", uia_rich=False).backend == "vision_input"
    assert select_backend(app_name="notepad.exe", uia_rich=True).backend == "cua_driver"

    assert escalate_backend("native_cli_ipc") == "cua_driver"
    assert escalate_backend("cua_driver") == "vision_input"
    assert escalate_backend("cua_driver", reason="cdp port open") == "browser_cdp"
    assert escalate_backend("browser_cdp") == "vision_input"
    assert escalate_backend("vision_input") is None


def test_unified_loop_unlimited_steps_anti_stall_resume_and_kill_switch(tmp_path) -> None:
    db_path = tmp_path / "runs.db"
    set_unrestricted(True, source="hud")

    # 1. Unlimited steps (> 12) run cleanly when Unrestricted is ON
    def long_exec(step: int, backend: str, goal: str, ctx: dict) -> StepResult:
        return StepResult(done=(step >= 20), state_hash=f"h-{step}", output=f"step {step}")

    loop = UnifiedComputerLoop(db_path=db_path, step_executor=long_exec)
    res_long = loop.run("build 20-step workflow", target_app="notepad.exe")
    assert res_long["status"] == "completed"
    assert res_long["steps_executed"] == 20

    # 2. Anti-stall escalation: 3 identical hashes on cua_driver -> escalate to vision_input
    seen_backends: list[str] = []

    def stall_exec(step: int, backend: str, goal: str, ctx: dict) -> StepResult:
        seen_backends.append(backend)
        if backend == "cua_driver":
            return StepResult(done=False, state_hash="stuck_hash")
        return StepResult(done=True, state_hash="moved_hash", output="vision recovered")

    loop_stall = UnifiedComputerLoop(db_path=db_path, stall_threshold=3, step_executor=stall_exec)
    res_stall = loop_stall.run("click canvas control", target_app="custom.exe")
    assert res_stall["status"] == "completed"
    assert seen_backends == ["cua_driver", "cua_driver", "cua_driver", "vision_input"]

    # 3. Kill-switch stops run immediately and checkpoint allows resume()
    def slow_exec(step: int, backend: str, goal: str, ctx: dict) -> StepResult:
        if step == 2:
            trigger_kill_switch("test_stop")
        return StepResult(done=(step >= 5), state_hash=f"s-{step}")

    loop_resume = UnifiedComputerLoop(db_path=db_path, step_executor=slow_exec)
    res_stopped = loop_resume.run("multi phase task", target_app="notepad.exe", run_id="run_ckpt_1")
    assert res_stopped["status"] == "stopped_by_user"
    saved = loop_resume.get_run("run_ckpt_1")
    assert saved is not None and saved["status"] == "stopped_by_user" and saved["step_index"] == 2

    set_unrestricted(True, source="hud")
    res_resumed = loop_resume.resume("run_ckpt_1")
    assert res_resumed["status"] == "completed"
    assert res_resumed["last_step"] == 5
    loop.close()
    loop_stall.close()
    loop_resume.close()


def test_mark58_header_unrestricted_toggle_live_badge_and_stop(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from ui_components.mark58_deck import Mark58HeaderBar

    app = QApplication.instance() or QApplication([])
    header = Mark58HeaderBar("JARVIS")
    header.resize(1280, 54)
    header.grab()  # Force static background + pill rect layout

    toggled: list[bool] = []
    stops: list[bool] = []
    header.unrestrictedToggled.connect(toggled.append)
    header.emergencyStopClicked.connect(lambda: stops.append(True))

    try:
        assert not header._unrestricted_pill_rect.isNull()
        QTest.mouseClick(header, Qt.MouseButton.LeftButton, pos=header._unrestricted_pill_rect.center().toPoint())
        app.processEvents()
        assert toggled == [True]
        assert header._unrestricted_enabled is True

        header.set_computer_status({
            "enabled": True,
            "active_run_id": "run_1",
            "active_backend": "cua_driver",
            "step_count": 14,
            "active_app": "Blender",
        })
        assert header._computer_status_text == "CUA · Step 14 · Blender"
        header.grab()
        assert not header._stop_pill_rect.isNull()

        QTest.mouseClick(header, Qt.MouseButton.LeftButton, pos=header._stop_pill_rect.center().toPoint())
        app.processEvents()
        assert stops == [True]
        assert header._unrestricted_enabled is False
        assert header._computer_status_text == ""
    finally:
        header.stop_timers()
        header.close()
        header.deleteLater()
        app.processEvents()


def test_router_does_not_misclassify_report_as_repo() -> None:
    dec = select_backend(goal="Controlla passo passo la finestra attiva e fai un report completo")
    assert dec.backend == "cua_driver"


def test_unified_computer_nonblocking_background_and_stale_stop_clear(tmp_path, monkeypatch) -> None:
    import time

    from actions import unified_computer as uc_action

    # Simulate an old kill-switch from a previous session
    trigger_kill_switch("previous_session_stop")
    assert computer_use.emergency_stop_triggered() is True

    loop = UnifiedComputerLoop(
        db_path=tmp_path / "bg_runs.db",
        step_executor=lambda step, backend, goal, ctx: StepResult(
            done=(step >= 2), state_hash=f"bg-{step}", output=f"done-{step}"
        ),
    )
    monkeypatch.setattr(uc_action, "_get_loop", lambda: loop)

    t0 = time.monotonic()
    res = json.loads(uc_action.unified_computer({"action": "run_task", "goal": "Controlla finestra attiva"}))
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert res["ok"] is True
    assert res["started"] is True
    assert res["background"] is True

    # Wait briefly for daemon worker to persist completed state
    deadline = time.monotonic() + 3.0
    saved = None
    while time.monotonic() < deadline:
        saved = loop.get_run(res["run_id"])
        if saved and saved["status"] == "completed":
            break
        time.sleep(0.02)
    assert saved is not None
    assert saved["status"] == "completed"
    assert saved["step_index"] == 2
    loop.close()


def test_cua_driver_autostart_daemon_and_type_text_delivery_recovery(monkeypatch) -> None:
    monkeypatch.setattr(cua, "find_driver", lambda: "fake-cua.exe")
    daemon_state = {"up": False}
    call_log: list[str] = []

    def fake_ensure(exe: str) -> bool:
        daemon_state["up"] = True
        call_log.append("auto_started")
        return True

    def fake_run(exe: str, args: list[str], stdin=None):
        tool = args[1] if len(args) > 1 else args[0]
        call_log.append(tool)
        if not daemon_state["up"]:
            return 1, "Cua Driver daemon is not running on \\\\.\\pipe\\cua-driver."
        if tool == "status":
            return 0, "ok"
        if tool == "type_text":
            return 0, json.dumps({
                "delivery": {"mode": "background"},
                "effect": "unverifiable",
                "escalation": {"reason": "delivery_failed"},
            })
        return 0, json.dumps({"ok": True})

    monkeypatch.setattr(cua, "_run", fake_run)
    monkeypatch.setattr(cua, "_ensure_daemon_running", fake_ensure)
    monkeypatch.setattr(cua, "_paste_text_foreground", lambda text: call_log.append(f"paste:{text}") or True)

    st = json.loads(cua.cua_driver({"action": "status"}))
    assert st["ok"] is True
    assert "auto_started" in call_log

    typed = json.loads(cua.cua_driver({"action": "type_text", "pid": 100, "window_id": 200, "text": "hello"}))
    assert typed["ok"] is True
    assert typed["delivery"] == "foreground_paste_fallback"
    assert "bring_to_front" in call_log
    assert "paste:hello" in call_log
