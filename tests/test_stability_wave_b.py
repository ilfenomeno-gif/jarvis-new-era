from __future__ import annotations

import asyncio
import gc
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def test_jarvis_ui_worker_calls_emit_qt_signals_and_wait_for_api_key_event():
    import ui

    assert hasattr(ui.MainWindow, "_phone_connected_sig")
    assert hasattr(ui.MainWindow, "_muted_sig")
    assert hasattr(ui.MainWindow, "_quit_sig")

    fake_win = SimpleNamespace(
        _muted=False,
        _muted_sig=MagicMock(),
        _phone_connected_sig=MagicMock(),
        _quit_sig=MagicMock(),
        _ready=False,
        _closing=False,
        _ready_evt=threading.Event(),
    )
    proxy = ui.JarvisUI.__new__(ui.JarvisUI)
    proxy._win = fake_win

    proxy.muted = True
    proxy.notify_phone_connected()
    proxy.quit()

    fake_win._muted_sig.emit.assert_called_once_with(True)
    fake_win._phone_connected_sig.emit.assert_called_once_with()
    fake_win._quit_sig.emit.assert_called_once_with()

    def _finish():
        time.sleep(0.05)
        fake_win._ready = True
        fake_win._ready_evt.set()

    t = threading.Thread(target=_finish, daemon=True)
    t.start()
    start = time.monotonic()
    proxy.wait_for_api_key()
    t.join(timeout=1.0)
    assert time.monotonic() - start < 1.0


def test_start_camera_stream_guards_against_duplicate_live_threads():
    import ui

    started = threading.Event()
    release = threading.Event()

    win = ui.MainWindow.__new__(ui.MainWindow)
    win._cam_lock = threading.Lock()
    win._cam_thread = None
    win._cam_stop = threading.Event()
    win._cam_stream_sig = MagicMock()

    def fake_loop():
        started.set()
        release.wait(timeout=2.0)

    win._cam_loop = fake_loop
    win.start_camera_stream()
    assert started.wait(timeout=1.0)
    first = win._cam_thread
    win.start_camera_stream()
    assert win._cam_thread is first
    release.set()
    first.join(timeout=1.0)


def test_audio_io_resets_vision_busy_when_send_fails_or_raises(monkeypatch):
    import main
    from runtime import audio_io

    class _DummySession:
        pass

    live = SimpleNamespace(
        session=_DummySession(),
        _barge_in_active=None,
        _recent_user_texts=[],
        _context_engine=None,
        ui=SimpleNamespace(write_log=lambda *_a, **_k: None),
        _hud=SimpleNamespace(push_chat=lambda *_a, **_k: None),
        _observe_pattern_feedback=lambda *_a, **_k: None,
        _pending_vision=(b"img", "image/jpeg", "cosa vedi?", 0),
        _vision_cam_active=True,
        _vision_close_pending=False,
        _vision_busy=True,
    )

    async def _send_false(*_a, **_k):
        return False

    monkeypatch.setattr(main.JarvisLive, "_send_live", _send_false)
    res = asyncio.run(
        audio_io._handle_turn_complete(live, live.session, [], [], False, None)
    )
    assert res == (False, False)
    assert live._vision_busy is False
    assert live._vision_cam_active is False

    live._pending_vision = (b"img", "image/jpeg", "cosa vedi?", 0)
    live._vision_busy = True
    live._vision_cam_active = True

    async def _send_boom(*_a, **_k):
        raise RuntimeError("send failed")

    monkeypatch.setattr(main.JarvisLive, "_send_live", _send_boom)
    with pytest.raises(RuntimeError, match="send failed"):
        asyncio.run(
            audio_io._handle_turn_complete(live, live.session, [], [], False, None)
        )
    assert live._vision_busy is False
    assert live._vision_cam_active is False


def test_scheduler_thread_survives_arbitrary_callback_exception(tmp_path):
    from core.scheduler import Scheduler

    scheduler = Scheduler(tmp_path / "tasks.json")
    attempts = {"count": 0}
    recovered = threading.Event()

    def _boom_run_due():
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("unexpected non-os error")
        recovered.set()
        return []

    scheduler.run_due = _boom_run_due
    scheduler.start(lambda _task: None)
    try:
        scheduler._wake.set()
        deadline = time.monotonic() + 3.0
        while not recovered.is_set() and time.monotonic() < deadline:
            scheduler._wake.set()
            time.sleep(0.05)
        assert recovered.is_set()
    finally:
        scheduler.stop()


def test_n8n_outbox_seen_cache_is_bounded(tmp_path, monkeypatch):
    from core import n8n_outbox

    monkeypatch.setattr(n8n_outbox, "_MAX_SEEN", 3)
    cfg_path = tmp_path / "n8n.json"
    cfg_path.write_text(
        json.dumps(
            {
                "base_url": "https://jarvis9090.app.n8n.cloud",
                "webhook_path": "/webhook/jarvis-bridge",
                "auth_header": "X-Jarvis-Token",
                "outbox": {"enabled": True, "webhook_path": "/webhook/jarvis-outbox"},
            }
        ),
        encoding="utf-8",
    )
    received: list[str] = []
    events = [{"id": f"e{i}", "text": f"msg {i}"} for i in range(5)]

    poller = n8n_outbox.OutboxPoller(
        on_event=received.append,
        secrets=SimpleNamespace(get=lambda _k: "tok"),
        config_path=cfg_path,
        http_post=lambda *_a, **_k: {"events": events},
    )

    out = poller.poll_once()
    assert out == 5
    assert len(received) == 5
    assert list(poller._seen.keys()) == ["e2", "e3", "e4"]


def test_mcp_transport_decode_failure_trips_breaker_and_handles_scalar_error():
    from core.mcp_transport import HttpMcpInvoker, McpTransportError

    bad_resp = MagicMock()
    bad_resp.status_code = 200
    bad_resp.headers = {"content-type": "application/json"}
    bad_resp.text = "{not-json"
    bad_resp.json.side_effect = ValueError("invalid json")
    session = MagicMock()
    session.post.return_value = bad_resp

    transport = HttpMcpInvoker(
        endpoint="https://mcp.example.com/mcp",
        token_getter=lambda: "tok",
        session=session,
        max_retries=0,
    )
    with pytest.raises(McpTransportError):
        transport._post({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}})
    assert transport._breaker.snapshot()["failures"] == 1

    transport._post = MagicMock(return_value={"error": "plain string error"})
    with pytest.raises(McpTransportError, match="plain string error"):
        transport._rpc("ping", {})


def test_browser_session_uses_weakset_and_joins_loop_thread():
    from actions.browser_control import _BrowserSession

    session = _BrowserSession("chromium")

    class _DummyPage:
        def on(self, *_a, **_k):
            pass

    page = _DummyPage()
    session._watch_page(page)
    assert page in session._watched_pages
    del page
    gc.collect()
    assert len(session._watched_pages) == 0

    loop = asyncio.new_event_loop()
    started = threading.Event()

    def _run_loop():
        asyncio.set_event_loop(loop)
        started.set()
        loop.run_forever()
        loop.close()

    thread = threading.Thread(target=_run_loop, daemon=True)
    thread.start()
    assert started.wait(timeout=1.0)
    session._loop = loop
    session._thread = thread
    session.close()
    assert not thread.is_alive()
    assert session._loop is None


def test_local_messages_trim_never_starts_with_orphan_tool_message():
    # Mirrors main.py orphan-tool boundary invariant after -40 tail slice
    sys_msg = {"role": "system", "content": "sys"}
    history = [sys_msg]
    for idx in range(42):
        history.append({"role": "tool" if idx < 5 else "user", "content": f"m{idx}"})
    tail = history[1:][-40:]
    while tail and isinstance(tail[0], dict) and tail[0].get("role") == "tool":
        tail = tail[1:]
    trimmed = [history[0], *tail]
    assert trimmed[0] is sys_msg
    assert trimmed[1]["role"] != "tool"


def test_memory_store_redacts_secrets_and_closes_on_shutdown(tmp_path):
    from core import jarvis_runtime
    from core.memory_store import MemoryStore

    db_path = tmp_path / "memory.sqlite3"
    store = MemoryStore(db_path)
    store.remember("session", "api_note", "key is sk-proj-supersecretvalue12345")
    recalled = store.recall("session", "api_note")
    assert recalled is not None
    assert "supersecretvalue" not in recalled

    jarvis_runtime.shutdown_runtime()
    db_path.unlink()
    assert not db_path.exists()
