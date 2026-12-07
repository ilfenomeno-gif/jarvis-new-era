from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace

import pytest

from core import confirm


@pytest.fixture
def keyed_gate(monkeypatch):
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown, hidden = [], []
    confirm.bind(lambda *args: shown.append(args), hidden.append, keyed=True)
    yield shown, hidden
    with confirm._lock:
        confirm._pending = None


def test_stale_hud_key_and_unkeyed_cannot_resolve_new_request(keyed_gate):
    shown, hidden = keyed_gate
    executed = []
    confirm.request("same", "one", "", lambda: executed.append("one"))
    old = shown[-1][0]
    confirm.resolve(False, key=old)
    confirm.request("same", "two", "", lambda: executed.append("two"))
    current = shown[-1][0]
    assert old != current
    confirm.resolve(True, key=old)
    confirm.resolve(True)
    assert confirm.pending_title() == "two"
    assert hidden == [old]
    assert executed == []
    confirm.resolve(False, key=current)
    assert hidden == [old, current]


def test_voice_and_hud_race_only_one_wins(keyed_gate):
    shown, hidden = keyed_gate
    done = threading.Event()
    actions = []
    confirm.request(
        "process-master-one", "one", "",
        lambda: (actions.append("executed"), done.set(), "done")[-1],
        process_voice=True,
    )
    token, _ = confirm.process_voice_candidate()
    captured = time.monotonic()
    barrier = threading.Barrier(3)

    def hud():
        barrier.wait()
        confirm.resolve(True, key=token)

    def voice():
        barrier.wait()
        confirm.resolve_process_voice(token, True, captured)

    threads = [threading.Thread(target=hud), threading.Thread(target=voice)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(2)
    assert done.wait(2)
    assert actions == ["executed"]
    assert hidden == [token]
    assert shown[0][0] == token


def test_hud_answer_during_banner_setup_is_retained_while_tts_is_busy(monkeypatch):
    shown = threading.Event()
    release_banner = threading.Event()
    speech_finished = threading.Event()
    executed = threading.Event()
    keys, replies = [], []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)

    def show(key, _title, _detail):
        keys.append(key)
        shown.set()
        assert release_banner.wait(2)

    confirm.bind(show, lambda _key: None, keyed=True)
    speech = threading.Thread(target=lambda: speech_finished.wait(2), daemon=True)
    requester = threading.Thread(
        target=lambda: replies.append(confirm.request("task", "Test", "", executed.set)),
        daemon=True,
    )
    speech.start()
    requester.start()
    try:
        assert shown.wait(1)
        confirm.resolve(True, key=keys[0])
        assert not executed.is_set()
        release_banner.set()
        requester.join(2)
        assert executed.wait(1)
        assert not speech_finished.is_set()
        assert "[CONFIRMATION_PENDING]" in replies[0]
    finally:
        release_banner.set()
        speech_finished.set()
        speech.join(2)
        requester.join(2)
        confirm.resolve(False, key=keys[0] if keys else None)


def test_hud_resolution_is_independent_of_active_speech_and_logs_safe_id(keyed_gate, caplog):
    import ui

    shown, _ = keyed_gate
    done = threading.Event()
    speech_finished = threading.Event()
    speech = threading.Thread(target=lambda: speech_finished.wait(2), daemon=True)
    speech.start()
    try:
        confirm.request("task", "Test", "", done.set)
        token = shown[-1][0]
        with caplog.at_level(logging.INFO, logger="core.confirm"):
            ui.MainWindow._on_confirm_answered(
                SimpleNamespace(_log=SimpleNamespace(append_log=pytest.fail)), token, True
            )
        assert done.wait(1)
        assert not speech_finished.is_set()
        assert "[CONFIRM] HUD authorize received" in caplog.text
        assert "resolved: allow=True" in caplog.text
        assert token not in caplog.text
    finally:
        speech_finished.set()
        speech.join(2)


def test_task_approval_is_audited_during_simulated_speech(keyed_gate, tmp_path):
    import ui
    from core.action_loader import ActionRecord, ActionRegistry
    from core.audit_log import AuditLog
    from core.task_runner import TaskRunner

    shown, _ = keyed_gate
    speech_finished, done = threading.Event(), threading.Event()
    effects = []

    def handler(parameters):
        effects.append(parameters)
        done.set()
        return "done"

    registry = ActionRegistry({
        "test_write": ActionRecord(
            name="test_write", handler=handler, valid=True, risk_class="write",
        ),
    }, lambda _message: None)
    audit = AuditLog(tmp_path / "audit.jsonl")
    runner = TaskRunner(
        registry, run_async=False, require_hud_approval=True, audit_log=audit,
        context_provider=lambda: "test-active-window",
    )
    speech = threading.Thread(target=lambda: speech_finished.wait(2), daemon=True)
    speech.start()
    try:
        runner.start("test", [{"tool": "test_write", "args": {"value": "example"}}])
        assert "[CONFIRMATION_PENDING]" in runner.confirm()
        ui.MainWindow._on_confirm_answered(
            SimpleNamespace(_log=SimpleNamespace(append_log=pytest.fail)),
            shown[-1][0], True,
        )
        assert done.wait(1)
        assert not speech_finished.is_set()
        assert effects == [{"value": "example"}]
        assert [entry["decision"] for entry in audit.entries()] == [
            "request", "approved", "execution_started", "executed",
        ]
    finally:
        speech_finished.set()
        speech.join(2)


def test_pending_confirmation_expires_and_cannot_authorize_later(keyed_gate, monkeypatch):
    shown, hidden = keyed_gate
    cancelled, executed = threading.Event(), threading.Event()
    monkeypatch.setattr(confirm, "TIMEOUT_SECONDS", 0.05)
    confirm.request("task", "Test", "", executed.set, on_cancel=cancelled.set)
    token = shown[-1][0]
    assert cancelled.wait(1)
    confirm.resolve(True, key=token)
    assert not executed.is_set()
    assert confirm.pending_title() == ""
    assert hidden == [token]
    assert "[CONFIRMATION_PENDING]" in confirm.request("next", "Next", "", lambda: None)
    confirm.resolve(False, key=shown[-1][0])


def test_stale_voice_and_non_process_request_fail_closed(keyed_gate):
    shown, _ = keyed_gate
    confirm.request("process-master-a", "one", "", lambda: None, process_voice=True)
    token, requested = confirm.process_voice_candidate()
    assert not confirm.resolve_process_voice(token, True, requested)
    confirm.resolve(False, key=token)
    confirm.request("process-master-a", "two", "", lambda: None, process_voice=True)
    replacement = shown[-1][0]
    assert not confirm.resolve_process_voice(token, True, time.monotonic())
    assert confirm.pending_title() == "two"
    confirm.resolve(False, key=replacement)
    confirm.request("other", "other", "", lambda: None)
    assert confirm.process_voice_candidate() is None
    assert not confirm.resolve_process_voice(shown[-1][0], True, time.monotonic())
    confirm.resolve(False, key=shown[-1][0])


def test_legacy_interface_supports_legacy_gate_but_not_voice(monkeypatch):
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown, hidden = [], []
    confirm.bind(lambda *args: shown.append(args), lambda: hidden.append(True))
    confirm.request("process-master-one", "one", "", lambda: None, process_voice=True)
    assert shown == [("one", "")]
    assert not confirm.keyed_interface_active()
    assert confirm.process_voice_candidate() is None
    confirm.resolve(False)
    assert hidden == [True]


def test_ui_ignores_stale_show_hide_and_answers(monkeypatch):
    import ui

    class Signal:
        def connect(self, callback):
            self.callback = callback

        def emit(self, value):
            self.callback(value)

    class Banner:
        def __init__(self, title, detail, parent):
            self.answered = Signal()
            self.hidden = False

        def hide(self):
            self.hidden = True

        def deleteLater(self):
            pass

    monkeypatch.setattr(ui, "ConfirmBanner", Banner)
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    window = SimpleNamespace(
        _confirm_overlay=None, _confirm_overlay_key=None,
        centralWidget=lambda: None, _centre_overlay=lambda _overlay: None,
        _log=SimpleNamespace(append_log=lambda _msg: None),
    )
    window._hide_confirm_banner = lambda key=None: ui.MainWindow._hide_confirm_banner(window, key)
    window._on_confirm_answered = lambda key, accepted: ui.MainWindow._on_confirm_answered(
        window, key, accepted
    )
    queued = []
    confirm.bind(lambda *args: queued.append(args), lambda key: queued.append(("hide", key)),
                 keyed=True)
    confirm.request("same", "old", "", lambda: None)
    old = queued[-1]
    ui.MainWindow._show_confirm_banner(window, *old)
    old_banner = window._confirm_overlay
    confirm.resolve(False, key=old[0])
    confirm.request("same", "new", "", lambda: None)
    new = queued[-1]
    ui.MainWindow._show_confirm_banner(window, *new)
    new_banner = window._confirm_overlay
    ui.MainWindow._hide_confirm_banner(window, old[0])
    ui.MainWindow._show_confirm_banner(window, *old)
    old_banner.answered.emit(True)
    assert window._confirm_overlay is new_banner and not new_banner.hidden
    assert confirm.pending_title() == "new"
    new_banner.answered.emit(False)
    assert confirm.pending_title() == ""
    ui.MainWindow._hide_confirm_banner(window, new[0])
    assert window._confirm_overlay is None


@pytest.mark.parametrize(
    ("info", "status", "calibration", "expected"),
    [
        (SimpleNamespace(inputBufferAdcTime=49.9, currentTime=50.1), False, (100.0, 50.0), 99.8),
        (SimpleNamespace(inputBufferAdcTime=49.9, currentTime=50.1), True, (100.0, 50.0), 0.0),
        (SimpleNamespace(inputBufferAdcTime=49.9, currentTime=50.1), False, None, 0.0),
        (SimpleNamespace(inputBufferAdcTime=49.9, currentTime=50.1), False, (98.0, 50.0), 0.0),
        (SimpleNamespace(inputBufferAdcTime=float("nan"), currentTime=50.1), False, (100.0, 50.0), 0.0),
        (SimpleNamespace(inputBufferAdcTime=52, currentTime=50.1), False, (100.0, 50.0), 0.0),
    ],
)
def test_audio_clock_mapping_rejects_unverifiable_frames(info, status, calibration, expected):
    from main import _process_voice_frame_time

    assert _process_voice_frame_time(info, status, calibration, 100.2) == pytest.approx(expected)


def test_inflight_voice_discarded_when_mic_becomes_unavailable(keyed_gate, monkeypatch):
    import numpy as np

    import main

    shown, _ = keyed_gate
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    executed = []

    class SlowSTT:
        def __init__(self, **_kwargs):
            pass

        def transcribe(self, _audio):
            started.set()
            release.wait(2)
            finished.set()
            return "confermo"

    monkeypatch.setattr(main, "WhisperSTT", SlowSTT)
    confirm.request("process-master-test", "target", "",
                    lambda: executed.append(True), process_voice=True)
    capture = main._ProcessVoiceCapture()
    silence = np.zeros(1024, dtype=np.int16)
    speech = np.full(1024, 3000, dtype=np.int16)
    for frame in [silence] * 7 + [speech] * 4 + [silence] * 10:
        capture.feed(frame, allowed=True, speaking=False, captured_at=time.monotonic())
    assert started.wait(2)
    capture.feed(silence, allowed=False, speaking=False, captured_at=time.monotonic())
    release.set()
    assert finished.wait(2)
    deadline = time.monotonic() + 2
    while capture._working and time.monotonic() < deadline:
        time.sleep(0.01)
    assert executed == []
    assert confirm.pending_title() == "target"
    confirm.resolve(False, key=shown[0][0])


def test_missing_local_stt_preserves_hud_confirmation(keyed_gate, monkeypatch):
    import numpy as np

    import main

    shown, _ = keyed_gate
    attempted = threading.Event()
    executed = []

    def unavailable(**options):
        assert options["local_files_only"] is True
        attempted.set()
        raise RuntimeError("local model missing")

    monkeypatch.setattr(main, "WhisperSTT", unavailable)
    confirm.request("process-master-test", "target", "",
                    lambda: executed.append(True), process_voice=True)
    capture = main._ProcessVoiceCapture()
    silence = np.zeros(1024, dtype=np.int16)
    speech = np.full(1024, 3000, dtype=np.int16)
    for frame in [silence] * 7 + [speech] * 4 + [silence] * 10:
        capture.feed(frame, allowed=True, speaking=False, captured_at=time.monotonic())
    assert attempted.wait(2)
    assert confirm.pending_title() == "target"
    assert executed == []
    confirm.resolve(False, key=shown[0][0])


def test_resolve_from_chat_handles_none_hud_required_and_ordinary(keyed_gate):
    shown, hidden = keyed_gate
    assert confirm.resolve_from_chat(True) == (False, "none")

    executed = []
    confirm.request("process-master-kill", "Kill proc", "pid 1", lambda: executed.append("killed") or "ok")
    proc_token = shown[-1][0]
    assert confirm.resolve_from_chat(True) == (False, "hud_required")
    assert confirm.pending_title() == "Kill proc"
    assert executed == []
    confirm.resolve(False, key=proc_token)

    done = threading.Event()
    confirm.request(
        "action-open",
        "Approve action: terminal_open",
        "terminal_open: {}",
        lambda: (executed.append("opened"), done.set(), "Opened PID 42")[-1],
    )
    ok, title = confirm.resolve_from_chat(True)
    assert ok is True
    assert title == "Approve action: terminal_open"
    assert done.wait(2)
    assert executed == ["opened"]
    assert confirm.pending_title() == ""
    assert len(hidden) == 2


def test_bind_on_result_reports_success_context_changed_cancel_and_error(monkeypatch):
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_result_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)

    shown, results = [], []
    done = threading.Event()
    confirm.bind(
        lambda *args: shown.append(args),
        lambda _k: None,
        keyed=True,
        on_result=lambda title, msg, ok: (results.append((title, msg, ok)), done.set()),
    )
    try:
        confirm.request("k1", "T1", "", lambda: "Launched!")
        confirm.resolve(True, key=shown[-1][0])
        assert done.wait(2)
        assert results[-1] == ("T1", "Launched!", True)

        done.clear()
        confirm.request("k2", "T2", "", lambda: "Active window changed after approval; action cancelled.")
        confirm.resolve(True, key=shown[-1][0])
        assert done.wait(2)
        assert results[-1] == ("T2", "Active window changed after approval; action cancelled.", False)

        done.clear()
        confirm.request("k3", "T3", "", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        confirm.resolve(True, key=shown[-1][0])
        assert done.wait(2)
        assert results[-1][0] == "T3" and results[-1][2] is False and "boom" in results[-1][1]

        done.clear()
        confirm.request("k4", "T4", "", lambda: "ok")
        confirm.resolve(False, key=shown[-1][0])
        assert done.wait(2)
        assert results[-1][0] == "T4" and results[-1][2] is False
    finally:
        with confirm._lock:
            confirm._pending = None


def test_confirm_banner_top_level_non_activating_and_centered(monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

    import ui
    from ui_components.overlays import ConfirmBanner

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.setGeometry(100, 120, 800, 600)
    banner = ConfirmBanner("Approve action: terminal_open", "detail", parent=parent)
    try:
        flags = banner.windowFlags()
        assert bool(flags & Qt.WindowType.Tool)
        assert bool(flags & Qt.WindowType.FramelessWindowHint)
        assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
        assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        assert banner.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert banner.focusPolicy() == Qt.FocusPolicy.NoFocus
        buttons = banner.findChildren(QPushButton)
        assert len(buttons) == 2
        assert all(btn.focusPolicy() == Qt.FocusPolicy.NoFocus for btn in buttons)

        win_stub = SimpleNamespace(centralWidget=lambda: parent)
        ui.MainWindow._centre_overlay(win_stub, banner)
        assert banner.x() >= 100 and banner.y() >= 120
    finally:
        banner.close()
        parent.close()
        app.processEvents()


def test_process_text_command_resolves_hud_and_cloud_pending_without_loop(keyed_gate):
    import main

    shown, _ = keyed_gate
    live = object.__new__(main.JarvisLive)
    logs, chats, idle_calls, sent_live = [], [], [], []
    live._hud = SimpleNamespace(push_chat=lambda r, m: chats.append((r, m)))
    live.ui = SimpleNamespace(write_log=logs.append, muted=True, set_state=lambda _s: None)
    live._asst_name = "Iris"
    live._brain_router = SimpleNamespace(backend="gemini")
    live._local_pending_confirmation = None
    live._loop = None
    live._user_turn_id = 0
    live._last_user_text = ""
    live._current_queue_task_id = lambda: "task-1"
    live._queue_task_is_active = lambda _tid: True
    live._set_task_idle_for_command = lambda idle, task_id=None: idle_calls.append((idle, task_id))
    live._send_live_text_content = lambda *a, **kw: sent_live.append((a, kw))

    executed = threading.Event()
    confirm.request("open-term", "Approve action: terminal_open", "cmd", lambda: (executed.set(), "PID 99")[-1])
    live._process_text_command("confermo")
    assert executed.wait(2)
    assert live._last_user_text == "confermo"
    assert live._user_turn_id == 1
    assert idle_calls[-1] == (True, "task-1")
    assert sent_live == []
    assert any("Conferma ricevuta" in msg for msg in logs)
    assert any(role == "assistant" and "Conferma ricevuta" in msg for role, msg in chats)

    # process-master-* must stay on HUD and inform user
    confirm.request("process-master-1", "Kill proc", "pid", lambda: "done")
    proc_token = shown[-1][0]
    live._process_text_command("confermo")
    assert confirm.pending_title() == "Kill proc"
    assert any("pop-up sulla HUD" in msg for _, msg in chats)
    confirm.resolve(False, key=proc_token)

    # Cloud _local_pending_confirmation for non-open_app_via_terminal tools cancels cleanly
    live._local_pending_confirmation = {"id": "1", "name": "terminal_run", "args": {"command": "echo hi"}}
    live._process_text_command("annulla")
    assert live._local_pending_confirmation is None
    assert idle_calls[-1] == (True, "task-1")
    assert any("Azione annullata" in msg for _, msg in chats)


def test_tool_dispatcher_routes_ordinary_destructive_registry_actions_to_hud_gate(keyed_gate, monkeypatch):
    import main
    from runtime import tool_dispatcher

    shown, _ = keyed_gate
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    live = object.__new__(main.JarvisLive)
    live._action_registry = SimpleNamespace(has=lambda name: name == "app_launcher")
    live._action_requires_confirmation = lambda name, _args=None: name == "app_launcher"
    fc = SimpleNamespace(id="1", name="app_launcher", args={"name": "notepad", "confirmed": True})

    gated_args, resp = tool_dispatcher._apply_pre_execution_gates(
        live, fc, "app_launcher", dict(fc.args), user_confirmed=False,
    )
    assert resp is None
    assert "confirmed" not in gated_args
    assert shown == []  # HUD prompt happens inside ActionRegistry.run() -> _request_hud_approval()


def test_live_session_binds_on_result_with_dynamic_assistant_name(monkeypatch):
    import asyncio

    from runtime import live_session

    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_result_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)

    logs, chats = [], []
    live = SimpleNamespace(
        _asst_name="Iris",
        _proactive=SimpleNamespace(start=lambda: None),
        _task_orchestrator=SimpleNamespace(start=lambda: asyncio.sleep(0)),
        _relay_task_events=lambda: asyncio.sleep(0),
        _sync_hud_plugins=lambda: None,
        _deliver_scheduled_task=lambda _t: None,
        _on_phone_connected=lambda: None,
        _action_registry=SimpleNamespace(),
        _process_dashboard_commands=lambda: asyncio.sleep(0),
        _background_tasks=set(),
        _hud=SimpleNamespace(push_chat=lambda r, m: chats.append((r, m)), say=lambda *_a, **_kw: None),
        ui=SimpleNamespace(
            show_confirm=lambda *_a: None,
            hide_confirm=lambda *_a: None,
            write_log=logs.append,
            process_voice_keyed_confirmation=True,
        ),
    )

    fake_main = SimpleNamespace(
        accessibility_hotkeys_enabled=lambda: False,
        confirm_gate=confirm,
        set_trim_notifier=lambda _fn: None,
        audio_devices=SimpleNamespace(configure=lambda *_a: None, prefetch=lambda: None),
        SEND_SAMPLE_RATE=16000,
        RECEIVE_SAMPLE_RATE=24000,
    )
    monkeypatch.setattr("runtime.live_session._main", lambda: fake_main)
    monkeypatch.setattr("ui_components.hud_host.use_html_hud", lambda: False)
    monkeypatch.setattr("core.scheduler.get_scheduler", lambda: SimpleNamespace(start=lambda _cb: None))

    async def _run():
        await live_session._start_session_services(live)

    asyncio.run(_run())
    try:
        assert callable(confirm._result_cb)
        confirm._result_cb("Approve action: terminal_open", "Opened PID 10", True)
        assert ("assistant", "Opened PID 10") in chats
        assert "Iris: Opened PID 10" in logs
        confirm._result_cb("Approve action: study_whiteboard", "Active window changed after approval; action cancelled.", False)
        assert ("system", "Approve action: study_whiteboard: Active window changed after approval; action cancelled.") in chats
        assert any(m.startswith("ERR:") and "Active window changed" in m for m in logs)
    finally:
        for t in list(live._background_tasks):
            t.cancel()
        with confirm._lock:
            confirm._pending = None
        confirm._result_cb = None


