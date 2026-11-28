"""Real regression tests for Phase 4 stabilization & security remediation."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from core.local_rag import LocalRAG
from core.plugin_loader import discover_plugins
from core.plugin_sandbox import SandboxError, run_sandboxed
from core.scheduler import Scheduler
from runtime import live_session, tool_dispatcher
from server.heartbeat import HeartbeatService

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Batch 1: Plugin sandbox real execution, ExceptionGroup, scheduler, SQLite
# ---------------------------------------------------------------------------


def test_real_sandbox_executes_bundled_plugins_with_internal_imports(
    tmp_path, monkeypatch,
):
    """Plugins importing core.* / plugins.* must run inside the real subprocess sandbox."""
    monkeypatch.setenv("JARVIS_TEST_SECRET_ENV", "super-secret-value")
    plugins_dir = PROJECT_ROOT / "plugins"
    monkeypatch.setattr(
        "core.plugin_loader.get_plugin_enabled", lambda _name: True,
    )
    registry = discover_plugins(plugins_dir, core_tool_names=set(), logger=lambda _m: None)

    calc_out = registry.run("calculator", {"expression": "6 * 7"})
    assert "42" in calc_out
    assert "ModuleNotFoundError" not in calc_out

    notes_out = registry.run("quick_notes", {"action": "list"})
    assert "ModuleNotFoundError" not in notes_out

    # Previously failed with ModuleNotFoundError: No module named 'core'
    shortcuts_out = registry.run("automation_shortcuts", {"action": "list"})
    assert "ModuleNotFoundError" not in shortcuts_out
    assert "shortcut" in shortcuts_out.lower() or "non ha" in shortcuts_out.lower()

    # Pomodoro persists state across separate sandboxed subprocess invocations
    state_file = tmp_path / "pomodoro_state.json"
    start_out = registry.run(
        "pomodoro_timer",
        {"action": "start", "work_minutes": 10, "_state_path": str(state_file)},
    )
    assert "avviato" in start_out.lower()

    status_out = registry.run(
        "pomodoro_timer",
        {"action": "status", "_state_path": str(state_file)},
    )
    assert "fase attuale" in status_out.lower()

    stop_out = registry.run(
        "pomodoro_timer",
        {"action": "stop", "_state_path": str(state_file)},
    )
    assert "interrotto" in stop_out.lower()


def test_sandbox_scrubs_parent_secrets_and_caps_stdout_overflow(
    tmp_path, monkeypatch,
):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-secret-should-not-leak")
    probe = tmp_path / "env_probe.py"
    probe.write_text(
        'PLUGIN = {"name": "env_probe", "description": "d", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        "import os\n"
        "def run(parameters):\n"
        '    return os.environ.get("GEMINI_API_KEY", "SCRUBBED")\n',
        encoding="utf-8",
    )
    assert run_sandboxed(probe, {}) == "SCRUBBED"

    flood = tmp_path / "flood.py"
    flood.write_text(
        'PLUGIN = {"name": "flood", "description": "d", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        "import sys\n"
        "def run(parameters):\n"
        "    sys.stdout.write('A' * 2_000_000)\n"
        "    sys.stdout.flush()\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )
    with pytest.raises(SandboxError, match="too large"):
        run_sandboxed(flood, {}, timeout=5.0)


def test_handle_connection_error_flattens_exception_group(monkeypatch):
    logs: list[str] = []

    class FakeWin:
        _ready = True

    live = SimpleNamespace(
        _thinking_enabled=True,
        _enhanced_live=True,
        _resume_handle="handle-123",
        _conn_backoff=3,
        ui=SimpleNamespace(
            write_log=logs.append,
            set_state=lambda _s: None,
            prompt_reconfig=lambda: None,
            _win=FakeWin(),
        ),
    )

    monkeypatch.setattr(
        "runtime.live_session._main",
        lambda: SimpleNamespace(
            _is_reconnect_signal=lambda _e: False,
            _keep_context_of=lambda _e: True,
            _live_log=lambda *_a, **_kw: None,
        ),
    )

    net_group = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [TimeoutError("connect timed out")],
    )
    reconnect_now = asyncio.run(
        live_session._handle_connection_error(live, net_group, resumed_with=False)
    )
    assert reconnect_now is False
    assert live._conn_backoff == 6
    assert any("6s" in msg for msg in logs)

    key_group = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [RuntimeError("API key not valid (1007)")],
    )
    reconnect_key = asyncio.run(
        live_session._handle_connection_error(live, key_group, resumed_with=False)
    )
    assert reconnect_key is True
    assert any("API key invalid" in msg for msg in logs)


def test_scheduler_survives_reconnect_and_stops_only_on_shutdown(
    tmp_path, monkeypatch,
):
    scheduler = Scheduler(tmp_path / "sched.json")
    attempts = 0
    shutdown_event = asyncio.Event()

    class FakeSessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    def fake_open_session(*_args, **_kwargs):
        nonlocal attempts
        attempts += 1
        if attempts >= 2:
            shutdown_event.set()
        return FakeSessionCtx()

    async def fake_handle_err(_live, _err, _resumed):
        return False

    live = SimpleNamespace(
        _shutdown_event=shutdown_event,
        _resume_handle=None,
        _engine_caps=None,
        _resolve_engine_caps=lambda: None,
        _build_config=lambda: {},
        _open_session=fake_open_session,
        _set_task_idle=lambda _v: None,
        _proactive=SimpleNamespace(start=lambda: None, stop=lambda: None),
        _task_orchestrator=SimpleNamespace(
            start=lambda: asyncio.sleep(0),
            shutdown=lambda: asyncio.sleep(0),
        ),
        _worker_llm=SimpleNamespace(close=lambda: asyncio.sleep(0)),
        _task_events_task=None,
        _sync_hud_plugins=lambda: None,
        _hud=SimpleNamespace(start=lambda **_kw: None, stop=lambda: None, url="http://127.0.0.1:8765"),
        _deliver_scheduled_task=lambda _t: None,
        _on_phone_connected=lambda: None,
        _action_registry=SimpleNamespace(),
        _process_dashboard_commands=lambda: asyncio.sleep(0),
        _relay_task_events=lambda: asyncio.sleep(0),
        _watch_reconnect=lambda: asyncio.sleep(0),
        _send_realtime=lambda: asyncio.sleep(0),
        _keepalive_loop=lambda: asyncio.sleep(0),
        _listen_audio=lambda: asyncio.sleep(0),
        _receive_audio=lambda: asyncio.sleep(0),
        _play_audio=lambda: asyncio.sleep(0),
        _run_system_monitor=lambda: asyncio.sleep(0),
        _run_background_monitor=lambda: asyncio.sleep(0),
        _relay_phone_audio=lambda: asyncio.sleep(0),
        _save_session_summary=lambda: asyncio.sleep(0),
        _initial_live_personality="",
        _context_engine=None,
        _session_log=[],
        _plugins_stopped_evt=asyncio.Event(),
        _plugin_registry=SimpleNamespace(stop_all=lambda **_kw: None),
        _dashboard=None,
        _n8n_outbox=None,
        _background_tasks=set(),
        set_speaking=lambda _v: None,
        stop_accessibility_hotkeys=lambda: None,
        ui=SimpleNamespace(
            write_log=lambda _m: None,
            set_state=lambda _s: None,
            show_hud_browser=lambda _u: None,
            show_confirm=lambda *_a, **_kw: None,
            hide_confirm=lambda *_a, **_kw: None,
        ),
    )

    fake_main = SimpleNamespace(
        LIVE_MODEL="models/test",
        API_CONFIG_PATH=tmp_path / "missing.json",
        SEND_SAMPLE_RATE=16000,
        RECEIVE_SAMPLE_RATE=24000,
        accessibility_hotkeys_enabled=lambda: False,
        confirm_gate=SimpleNamespace(bind=lambda **_kw: None),
        set_trim_notifier=lambda _fn: None,
        audio_devices=SimpleNamespace(configure=lambda *_a: None, prefetch=lambda: None),
        _live_log=lambda *_a, **_kw: None,
        _LIVE_KEEPALIVE_SECONDS=60.0,
        _is_reconnect_signal=lambda _e: False,
        _keep_context_of=lambda _e: True,
        JarvisLive=SimpleNamespace(
            _send_live=lambda *_a, **_kw: asyncio.sleep(0),
            _audio_send_lock=lambda _l: asyncio.Lock(),
        ),
    )
    monkeypatch.setattr("runtime.live_session._main", lambda: fake_main)
    monkeypatch.setattr("runtime.live_session._handle_connection_error", fake_handle_err)
    monkeypatch.setattr("core.scheduler.get_scheduler", lambda: scheduler)
    monkeypatch.setattr(
        "core.live_personality.LivePersonality",
        lambda *_a, **_kw: SimpleNamespace(run=lambda: asyncio.sleep(0)),
    )

    scheduler_alive_mid_run = []
    orig_stop = scheduler.stop

    def spy_stop():
        scheduler_alive_mid_run.append(bool(scheduler._thread and scheduler._thread.is_alive()))
        orig_stop()

    monkeypatch.setattr(scheduler, "stop", spy_stop)

    # First session fails cleanly inside TaskGroup -> reconnects; scheduler must stay alive
    # until final shutdown.
    async def fail_watch():
        if attempts == 1:
            raise TimeoutError("transient disconnect")

    live._watch_reconnect = fail_watch

    asyncio.run(live_session.run_session_loop(live))
    assert attempts == 2
    assert len(scheduler_alive_mid_run) == 1
    assert scheduler_alive_mid_run[0] is True


def test_vision_busy_resets_when_screen_capture_raises(monkeypatch):
    live = SimpleNamespace(
        _vision_busy=False,
        _vision_last_time=0.0,
        _vision_cam_active=False,
        _pending_vision=None,
        ui=SimpleNamespace(start_camera_stream=lambda: None),
    )

    def boom():
        raise RuntimeError("display capture unavailable")

    monkeypatch.setattr(
        "runtime.tool_dispatcher._main",
        lambda: SimpleNamespace(_lazy=lambda name: boom if name == "_capture_screen" else None),
    )

    with pytest.raises(RuntimeError, match="display capture unavailable"):
        asyncio.run(
            tool_dispatcher._handle_screen_process(
                live, SimpleNamespace(id="1"), {"angle": "screen"}, lambda _t: None, None,
            )
        )
    assert live._vision_busy is False


def test_sqlite_queries_do_not_leak_handles(tmp_path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "note.txt").write_text("alpha beta gamma jarvis phase4", encoding="utf-8")
    allowlist = tmp_path / "rag_allowlist.json"
    allowlist.write_text(
        json.dumps({"roots": {"notes": str(docs_dir)}}),
        encoding="utf-8",
    )
    rag_db = tmp_path / "rag.sqlite3"
    rag = LocalRAG(allowlist_path=allowlist, index_path=rag_db)
    rag.index_root("notes")

    hb_db = tmp_path / "heartbeat.sqlite3"
    hb = HeartbeatService(hb_db, max_rows=50)

    proc = psutil.Process(os.getpid())
    # Warm-up
    rag.search("jarvis")
    hb.record_once()

    before_handles = proc.num_handles() if sys.platform == "win32" else proc.num_fds()
    for _ in range(125):
        assert rag.search("jarvis")
        hb.record_once()
    after_handles = proc.num_handles() if sys.platform == "win32" else proc.num_fds()

    assert after_handles - before_handles < 20
    # On Windows an unclosed SQLite handle raises PermissionError on unlink
    rag_db.unlink()
    hb_db.unlink()
