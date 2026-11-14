import queue
import threading
import time
from types import SimpleNamespace

import main
from main import JarvisLive


def _live_with_worker(monkeypatch, process, *, command_timeout=0.2):
    monkeypatch.setattr(main, "_COMMAND_IDLE_TIMEOUT_SECONDS", command_timeout)
    monkeypatch.setattr(main, "_QUEUE_WATCHDOG_SECONDS", 1.0)
    live = object.__new__(JarvisLive)
    live._command_fifo = queue.Queue()
    live._command_idle_event = threading.Event()
    live._command_idle_event.set()
    live._command_worker_active = threading.Event()
    messages = []
    live.ui = SimpleNamespace(write_log=messages.append)
    live._hud = SimpleNamespace(push_chat=lambda _role, message: messages.append(message))
    live._set_task_idle = lambda idle: (
        live._command_idle_event.set()
        if idle
        else live._command_idle_event.clear()
    )
    live._cancel_screen_analysis = lambda: None
    live._process_text_command = process
    live._messages = messages
    logs = []
    live._queue_log = lambda phase, detail="": logs.append((phase, detail))
    return live, logs


def _run(live, command="request"):
    live._command_fifo.put((command, True))
    live._command_fifo.put(None)
    worker = threading.Thread(target=live._run_command_queue, daemon=True)
    worker.start()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert live._command_fifo.unfinished_tasks == 0


def test_agent_timeout_map_preserves_requested_limits():
    assert JarvisLive._command_timeout_for_tool("coder_agent") == 60
    assert JarvisLive._command_timeout_for_tool("devops_agent") == 90
    assert JarvisLive._command_timeout_for_tool("fix_github_issue") == 90
    assert JarvisLive._command_timeout_for_tool("gui_workflow") == 300
    assert JarvisLive._command_timeout_for_tool("gui_screen_watchdog") == 330
    assert JarvisLive._command_timeout_for_tool("multi_agent_coder") == 60
    assert JarvisLive._command_timeout_for_tool("code_helper") == 45
    assert JarvisLive._command_timeout_for_tool("check_cpu") == 20


def test_coder_finishing_before_timeout_does_not_trigger_watchdog(monkeypatch):
    monkeypatch.setattr(main, "_COMMAND_TIMEOUTS", {"coder_agent": 0.2})
    signals = []
    finished = threading.Event()

    def process(_text, **_kwargs):
        live._set_task_idle(False)
        signals.append(live._set_active_queue_command_tool("coder_agent"))
        time.sleep(0.05)
        live._set_task_idle(True)
        finished.set()

    live, logs = _live_with_worker(monkeypatch, process)
    _run(live)

    assert finished.is_set()
    assert signals and not signals[0].is_set()
    assert not any(phase == "Timeout scattato" for phase, _ in logs)


def test_coder_timeout_releases_at_configured_deadline_and_signals_cancellation(
    monkeypatch,
):
    monkeypatch.setattr(main, "_COMMAND_TIMEOUTS", {"coder_agent": 0.12})
    signals = []
    cancellation_seen = threading.Event()
    started_at = []

    def process(_text, **_kwargs):
        live._set_task_idle(False)
        signal = live._set_active_queue_command_tool("coder_agent")
        signals.append(signal)
        started_at.append(time.monotonic())
        assert signal is not None
        signal.wait()
        cancellation_seen.set()

    live, logs = _live_with_worker(monkeypatch, process)
    _run(live)

    assert cancellation_seen.wait(1)
    assert signals[0].is_set()
    timeout_entry = next(
        (phase, detail)
        for phase, detail in logs
        if phase == "Comando coder_agent:"
        and "timeout=0.12s" in detail
        and "elapsed=" in detail
    )
    assert timeout_entry[0] == "Comando coder_agent:"
    assert time.monotonic() - started_at[0] < 0.8


def test_check_cpu_uses_default_timeout_and_normal_command_can_finish(monkeypatch):
    monkeypatch.setattr(main, "_COMMAND_TIMEOUTS", {})
    signals = []

    def process(_text, **_kwargs):
        live._set_task_idle(False)
        signal = live._set_active_queue_command_tool("check_cpu")
        signals.append(signal)
        assert signal is not None
        signal.wait()

    live, logs = _live_with_worker(monkeypatch, process, command_timeout=0.12)
    _run(live)
    assert signals[0].is_set()
    assert any(
        phase == "Comando check_cpu:" and "timeout=0.12s" in detail
        for phase, detail in logs
    )

    completed = threading.Event()

    def normal_process(_text, **_kwargs):
        live._set_task_idle(False)
        time.sleep(0.05)
        live._set_task_idle(True)
        completed.set()

    live, logs = _live_with_worker(monkeypatch, normal_process, command_timeout=0.2)
    _run(live)
    assert completed.is_set()
    assert not any(phase == "Timeout scattato" for phase, _ in logs)


def test_crashing_command_releases_fifo_immediately(monkeypatch):
    completed = threading.Event()

    def process(text, **_kwargs):
        if text == "broken":
            raise RuntimeError("simulated failure")
        completed.set()

    live, logs = _live_with_worker(monkeypatch, process)
    live._command_fifo.put(("broken", True))
    live._command_fifo.put(("next", True))
    live._command_fifo.put(None)
    worker = threading.Thread(target=live._run_command_queue, daemon=True)
    worker.start()
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert completed.is_set()
    assert any("Comando non riuscito" in message for message in live._messages)
