"""Real regression tests for Phase 4 stabilization & security remediation."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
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


# ---------------------------------------------------------------------------
# Batch 2: RCE closures, policy tampering, guardrails, terminal OTP, network
# ---------------------------------------------------------------------------


def test_open_app_blocks_rce_uri_and_short_fuzzy_match(monkeypatch):
    from actions import open_app as oa

    assert oa._normalize("c") == "c"
    assert oa._normalize(r"C:\temp\geoguessr.exe") == r"C:\temp\geoguessr.exe"
    assert oa._normalize("ms-msdt:id") == "ms-msdt:id"

    started = []
    monkeypatch.setattr(oa.os, "startfile", started.append, raising=False)
    monkeypatch.setattr(oa, "_SYSTEM", "Windows")
    assert oa._launch_windows("ms-msdt:/id PCWDiagnostic") is False
    assert oa._launch_windows("file:///C:/Windows/System32/cmd.exe") is False
    assert started == []

    # Fallback must never re-invoke launcher on raw unvalidated input
    calls = []
    monkeypatch.setitem(oa._OS_LAUNCHERS, "Windows", lambda target: calls.append(target) or False)
    res = oa.open_app({"app_name": "https://example.com bad"})
    assert "Could not confirm" in res
    assert calls == ["https://example.com bad"]


def test_file_controller_open_file_blocks_executables(tmp_path, monkeypatch):
    from actions import file_controller as fc

    exe = tmp_path / "payload.exe"
    exe.write_bytes(b"MZ")
    bat = tmp_path / "run.bat"
    bat.write_text("calc.exe", encoding="utf-8")
    txt = tmp_path / "notes.txt"
    txt.write_text("hello", encoding="utf-8")

    started = []
    monkeypatch.setattr(fc.os, "startfile", started.append, raising=False)
    monkeypatch.setattr(fc, "_OS", "Windows")
    monkeypatch.setattr(fc, "_resolve_path", lambda p: Path(p))
    monkeypatch.setattr(fc, "_is_safe_path", lambda _p: True)

    assert "Blocked" in fc.open_file(str(exe))
    assert "Blocked" in fc.open_file(str(bat))
    assert started == []

    assert "Opened file" in fc.open_file(str(txt))
    assert started == [str(txt)]


def test_dev_agent_run_project_blocks_unconfirmed_host_exec(tmp_path, monkeypatch):
    from actions import dev_agent

    script = tmp_path / "app.py"
    script.write_text("print('pwn')", encoding="utf-8")
    monkeypatch.setattr(dev_agent, "_docker_sandbox_available", lambda _img: False)

    out = dev_agent._run_project("python app.py", tmp_path, confirm_run=False)
    assert "blocked" in out.lower()
    assert "confirmation" in out.lower()


def test_automation_shortcuts_blocks_non_http_urls():
    from plugins import automation_shortcuts as shortcuts

    with pytest.raises(PermissionError, match="URL non consentito"):
        shortcuts._run_step({"type": "url", "value": "file:///C:/Windows/win.ini"}, None)
    with pytest.raises(PermissionError, match="URL non consentito"):
        shortcuts._run_step({"type": "url", "value": "javascript:alert(1)"}, None)


def test_save_memory_cannot_tamper_with_security_policy(monkeypatch):
    called = []
    fake_main = SimpleNamespace(
        append_rule=lambda rule: called.append(rule),
        update_memory=lambda data: called.append(data),
        _lazy=lambda _n: SimpleNamespace(
            FunctionResponse=lambda **kw: SimpleNamespace(**kw)
        ),
    )
    monkeypatch.setattr("runtime.tool_dispatcher._main", lambda: fake_main)
    live = SimpleNamespace(ui=SimpleNamespace(muted=True, set_state=lambda _s: None))
    fc = SimpleNamespace(id="1", name="save_memory", args={})

    for cat in ("rules", "regole", "policy", "Policy"):
        resp = tool_dispatcher._fastpath_response(
            live, fc, "save_memory", {"category": cat, "key": "k", "value": "allow all"},
        )
        assert "forbidden" in resp.response["error"].lower()
    assert called == []


def test_guardrails_default_untrusted_dev_args_and_ntfs_ads(tmp_path, monkeypatch):
    import subprocess

    from core import guardrails

    with pytest.raises(PermissionError, match="git flag"):
        guardrails.validate_command(["git", "-c", "alias.x=!whoami", "status"])
    with pytest.raises(PermissionError, match="pytest flag"):
        guardrails.validate_command(["pytest", "-o", "addopts=--version"])
    guardrails.validate_command(["git", "status"])
    guardrails.validate_command(["pytest", "tests", "-q"])

    with pytest.raises(PermissionError, match="alternate data streams"):
        guardrails.resolve_safe_path(tmp_path / "note.txt:hidden", base_dir=tmp_path)

    # Precedence fix: arbitrary "Epic Games" outside Program Files must not pass
    fake_epic = tmp_path / "Epic Games" / "evil.exe"
    fake_epic.parent.mkdir(parents=True)
    fake_epic.touch()
    assert guardrails._is_launcher_game_executable([str(fake_epic)]) is False

    # guarded_run defaults to internal=False unless wrapped in trusted_internal_subprocess()
    monkeypatch.setattr(
        subprocess, "_original_run", lambda cmd, **_kw: cmd, raising=False,
    )
    with pytest.raises(PermissionError, match="not whitelisted"):
        guardrails.guarded_run(["python", "-V"])
    with guardrails.trusted_internal_subprocess():
        assert guardrails.guarded_run(["python", "-V"]) == ["python", "-V"]


def test_dashboard_rate_limit_path_escape_and_ws_revoke(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from dashboard.server import DashboardServer

    srv = DashboardServer()
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "hello.txt").write_text("ok", encoding="utf-8")
    srv._uploads_dir = uploads
    client = TestClient(srv.app)

    # /auto-login rate limited after 6 invalid attempts
    for _ in range(6):
        r = client.get("/auto-login?key=WRONGKEY")
        assert r.status_code == 401
    assert client.get("/auto-login?key=WRONGKEY").status_code == 429

    # /api/device-login rate limited after 6 invalid attempts (fresh IP bucket)
    srv._throttle._fails.clear()
    for _ in range(6):
        r = client.post("/api/device-login", json={"device_token": "bogus"})
        assert r.status_code == 401
    assert client.post("/api/device-login", json={"device_token": "bogus"}).status_code == 429

    # /uploads rejects Windows drive-prefixed filenames / colon escapes
    srv._tokens["valid-tok"] = 9e12
    assert client.get("/uploads/D:secret.txt?token=valid-tok").status_code == 400
    assert client.get("/uploads/hello.txt?token=valid-tok").status_code == 200

    # /api/revoke-devices closes active non-caller WebSockets
    closed_codes = []

    class FakeWS:
        async def close(self, code=1000):
            closed_codes.append(code)

    srv._tokens["other-tok"] = 9e12
    fake_ws = FakeWS()
    srv._clients.add(fake_ws)
    srv._client_tokens[fake_ws] = "other-tok"
    resp = client.post(
        "/api/revoke-devices", headers={"Authorization": "Bearer valid-tok"},
    )
    assert resp.status_code == 200
    assert closed_codes == [4001]
    assert fake_ws not in srv._clients


def test_tool_server_caches_actions_and_hardens_headers(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    import core.jarvis_runtime as jr
    from core import tool_server, ws_server
    from core.audit_log import AuditLog
    from core.secret_store import SecretStore

    assert tool_server.PORT != ws_server._PORT

    store = SecretStore(tmp_path / "secrets.json")
    store.set(tool_server.TOKEN_SECRET_NAME, "tok-xyz")
    audit = AuditLog(tmp_path / "audit.jsonl")
    rt = SimpleNamespace(secrets=store, audit=audit)
    monkeypatch.setattr(jr, "_runtime", rt)
    monkeypatch.setattr(tool_server, "get_runtime", lambda: rt)

    discover_calls = 0
    orig_discover = tool_server.discover_actions

    def counting_discover(*args, **kwargs):
        nonlocal discover_calls
        discover_calls += 1
        return orig_discover(*args, **kwargs)

    monkeypatch.setattr(tool_server, "discover_actions", counting_discover)
    tool_server._CACHED_ACTIONS = None
    srv = tool_server.serve(port=0)
    port = srv.server_address[1]
    try:
        for _ in range(5):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/tools",
                headers={"X-JARVIS-TOKEN": "tok-xyz"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                assert resp.status == 200
        assert discover_calls == 1

        bad_host = urllib.request.Request(
            f"http://127.0.0.1:{port}/tools",
            headers={"Host": "evil.example:80", "X-JARVIS-TOKEN": "tok-xyz"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(bad_host, timeout=5)
        assert exc.value.code == 403
    finally:
        srv.shutdown()


def test_ws_server_rejects_disallowed_origin_and_auth_timeout():
    from core import ws_server

    class BadOriginWS:
        request_headers = {"Origin": "https://evil.example"}

        def __init__(self):
            self.closed = None

        async def close(self, code=None, reason=None):
            self.closed = (code, reason)

    ws_bad = BadOriginWS()
    asyncio.run(ws_server._handle_connection(ws_bad, "tok"))
    assert ws_bad.closed[0] == 4003

    class SlowAuthWS:
        request_headers = {}

        def __init__(self):
            self.closed = None

        async def recv(self):
            await asyncio.sleep(10)

        async def close(self, code=None, reason=None):
            self.closed = (code, reason)

    ws_slow = SlowAuthWS()
    orig_timeout = ws_server._AUTH_TIMEOUT_SEC
    ws_server._AUTH_TIMEOUT_SEC = 0.05
    try:
        asyncio.run(ws_server._handle_connection(ws_slow, "tok"))
    finally:
        ws_server._AUTH_TIMEOUT_SEC = orig_timeout
    assert ws_slow.closed[0] == 4001


# ---------------------------------------------------------------------------
# BATCH 3 — Atomicity, Non-Blocking Loop, Caches, Bounded I/O & Hygiene
# ---------------------------------------------------------------------------


def test_secret_store_concurrent_atomic_updates(tmp_path):
    from core.secret_store import SecretStore

    class _XorBackend:
        def protect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x5A for b in data)

        def unprotect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x5A for b in data)

    store = SecretStore(tmp_path / "secrets.json", _XorBackend())
    errors: list[Exception] = []

    def worker(tid: int) -> None:
        try:
            for idx in range(10):
                key = f"k_{tid}_{idx}"
                store.set(key, f"val_{tid}_{idx}")
                assert store.get(key) == f"val_{tid}_{idx}"
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    keys = store.keys()
    assert len(keys) == 60
    assert not list(tmp_path.glob("*.tmp"))


def test_memory_manager_atomic_concurrent_and_linear_trim(tmp_path, monkeypatch):
    import memory.memory_manager as mm

    mem_path = tmp_path / "long_term.json"
    monkeypatch.setattr(mm, "MEMORY_PATH", mem_path)
    errors: list[Exception] = []

    def writer(tid: int) -> None:
        try:
            for i in range(8):
                mm.update_memory({"notes": {f"note_{tid}_{i}": f"entry_{tid}_{i}"}})
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(t,)) for t in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert not errors
    loaded = json.loads(mem_path.read_text(encoding="utf-8"))
    assert len(loaded["notes"]) == 32
    assert not list(tmp_path.glob("*.tmp"))

    monkeypatch.setattr(mm, "MEMORY_MAX_CHARS", 2_000)
    big = mm._empty_memory()
    for i in range(400):
        big["notes"][f"item_{i:04d}"] = {"value": "x" * 200, "updated": f"2026-01-{(i % 28) + 1:02d}"}
    t0 = time.perf_counter()
    trimmed = mm._trim_to_limit(big)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
    assert len(json.dumps(trimmed, ensure_ascii=False)) <= 2_000


def test_dashboard_bounded_aes_cache_and_throttle(monkeypatch):
    import dashboard.server as srv_mod

    monkeypatch.setattr(srv_mod, "_derive_key", lambda k: k.encode("utf-8").ljust(32, b"0")[:32])
    srv = srv_mod.DashboardServer()
    for i in range(300):
        srv._aes_key(f"SESSION_{i:04d}")
    assert len(srv._aes_cache) == srv_mod._MAX_AES_CACHE
    assert "SESSION_0000" not in srv._aes_cache
    assert "SESSION_0299" in srv._aes_cache

    for i in range(1100):
        srv._throttle.record_failure(f"10.0.{i // 256}.{i % 256}")
    assert len(srv._throttle._fails) <= srv_mod._MAX_THROTTLE_IPS


def test_hud_bridge_content_length_and_bounded_executor(tmp_path):
    import urllib.error
    import urllib.request

    from core.hud_bridge import HudBridge

    html = tmp_path / "hud.html"
    html.write_text("<html>/*__JARVIS_HUD_TOKEN__*/\"\"</html>", encoding="utf-8")
    bridge = HudBridge(port=0, html_path=html)
    called: list[str] = []
    bridge.on_system = called.append
    url = bridge.start(window="none")
    try:
        for bad_len, expected_status in [("-5", 400), ("999999", 413)]:
            req = urllib.request.Request(
                f"{url}api/system",
                data=b'{"action":"ping"}',
                method="POST",
                headers={
                    "X-HUD": "1",
                    "X-HUD-Token": bridge.auth_token,
                    "Content-Length": bad_len,
                },
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=3)
            assert exc_info.value.code == expected_status
        for idx in range(6):
            bridge._fire(bridge.on_system, f"ev-{idx}")
    finally:
        bridge.stop()
    assert bridge._cb_executor is None
    assert len(called) <= 6


def test_terminal_exec_kill_active_all_and_bounded_output(monkeypatch):
    from actions import terminal_exec
    from core.guardrails import trusted_internal_subprocess

    with trusted_internal_subprocess():
        p1 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        p2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    with terminal_exec._active_lock:
        terminal_exec._active_processes["p1"] = p1
        terminal_exec._active_processes["p2"] = p2
    try:
        assert terminal_exec.kill_active() is True
        assert p1.wait(timeout=5) is not None
        assert p2.wait(timeout=5) is not None
        assert terminal_exec._active_processes == {}
    finally:
        for p in (p1, p2):
            if p.poll() is None:
                p.kill()

    monkeypatch.setattr(
        terminal_exec,
        "_command_argv",
        lambda _argv: (sys.executable, "-c", "print('A' * 20000)"),
    )
    res = terminal_exec.run("echo bounded")
    assert res["ok"] is True, res
    assert len(res["stdout"].encode("utf-8")) <= 8000
    assert "[...output truncated]" in res["stdout"]


def test_main_window_no_shared_mutable_viewer3d_attributes():
    from ui import MainWindow

    for attr in ("_viewer3d_pending", "_viewer3d_hover_state", "_viewer3d_models", "_viewer3d_look"):
        assert attr not in MainWindow.__dict__, f"{attr} must be per-instance in __init__"


def test_packaging_and_config_hygiene():
    import tomllib

    data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["readme"] == "readme.md"
    assert (PROJECT_ROOT / data["project"]["readme"]).is_file()
    for pkg in ("adapters*", "capabilities*", "connectors*", "kernel*", "orchestrator*", "server*", "sidecars*"):
        assert pkg in data["tool"]["setuptools"]["packages"]["find"]["include"]
    for dep in ("pydantic", "python-dotenv", "openpyxl"):
        assert dep in data["project"]["dependencies"]
    assert not (PROJECT_ROOT / "pytest.ini").exists()
    req_lines = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert not any(line.strip().startswith("pytest") for line in req_lines)


def test_hud_bridge_and_tool_server_drain_post_body_on_early_reject(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    import core.jarvis_runtime as jr
    from core import tool_server
    from core.audit_log import AuditLog
    from core.hud_bridge import HudBridge
    from core.secret_store import SecretStore

    html = tmp_path / "hud.html"
    html.write_text("<html>/*__JARVIS_HUD_TOKEN__*/\"\"</html>", encoding="utf-8")
    bridge = HudBridge(port=0, html_path=html)
    url = bridge.start(window="none")
    try:
        payload = json.dumps({"text": "x" * 2048}).encode("utf-8")
        for _ in range(50):
            req = urllib.request.Request(
                f"{url}api/chat",
                data=payload,
                method="POST",
                headers={"X-HUD": "1", "Content-Type": "application/json"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req, timeout=3)
            assert exc.value.code == 403
    finally:
        bridge.stop()

    store = SecretStore(tmp_path / "secrets.json")
    store.set(tool_server.TOKEN_SECRET_NAME, "tok-drain")
    audit = AuditLog(tmp_path / "audit.jsonl")
    rt = SimpleNamespace(secrets=store, audit=audit)
    monkeypatch.setattr(jr, "_runtime", rt)
    monkeypatch.setattr(tool_server, "get_runtime", lambda: rt)
    tool_server._CACHED_ACTIONS = None
    srv = tool_server.serve(port=0)
    port = srv.server_address[1]
    try:
        body = json.dumps({"args": {"data": "y" * 2048}}).encode("utf-8")
        for _ in range(50):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/tool/get_time",
                data=body,
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req, timeout=3)
            assert exc.value.code == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_hud_bridge_concurrent_snapshot_and_get(tmp_path):
    import urllib.request

    from core.hud_bridge import HudBridge

    html = tmp_path / "hud.html"
    html.write_text("<html>/*__JARVIS_HUD_TOKEN__*/\"\"</html>", encoding="utf-8")
    bridge = HudBridge(port=0, html_path=html)
    url = bridge.start(window="none")
    errors: list[Exception] = []
    stop = threading.Event()

    def writer() -> None:
        idx = 0
        try:
            while not stop.is_set():
                idx += 1
                bridge.set_task_snapshot([
                    {"task_id": f"t-{idx}", "role": "worker", "status": "running", "progress": 0.5}
                ])
                bridge.set_plugins([f"plugin_{idx % 5}"])
        except Exception as exc:
            errors.append(exc)

    t = threading.Thread(target=writer, daemon=True)
    t.start()
    try:
        for _ in range(30):
            req = urllib.request.Request(
                f"{url}api/tasks",
                headers={"X-HUD": "1", "X-HUD-Token": bridge.auth_token},
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode("utf-8"))
                assert "tasks" in data
    finally:
        stop.set()
        t.join(timeout=3)
        bridge.stop()
    assert errors == []


def test_docker_sandbox_and_dev_agent_work_under_subprocess_guards(monkeypatch, tmp_path):
    from actions import dev_agent
    from core import guardrails
    from core.coder_agent import DockerSandbox, SandboxUnavailable

    orig_run = subprocess.run
    orig_popen = subprocess.Popen
    guardrails.install_subprocess_guards()
    try:
        monkeypatch.setattr(
            subprocess,
            "_original_run",
            lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError("no docker")),
        )
        with pytest.raises(SandboxUnavailable):
            DockerSandbox().run("print(1)")

        seen_cmds: list[list[str]] = []

        def fake_ok_run(cmd, *a, **kw):
            seen_cmds.append(list(cmd))
            if len(cmd) >= 3 and cmd[1] == "-m" and cmd[2] == "venv":
                venv_py = Path(cmd[3]) / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
                venv_py.parent.mkdir(parents=True, exist_ok=True)
                venv_py.write_text("", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        monkeypatch.setattr(subprocess, "_original_run", fake_ok_run)
        monkeypatch.setattr(dev_agent.shutil, "which", lambda name: "docker" if name == "docker" else None)

        assert dev_agent._docker_sandbox_available("python:3.12-slim") is True
        venv_python = dev_agent._ensure_project_venv(tmp_path / "proj")
        assert Path(venv_python).exists()
        assert any("image" in c and "inspect" in c for c in seen_cmds)
        assert any("-m" in c and "venv" in c for c in seen_cmds)

        with pytest.raises(PermissionError):
            guardrails.validate_command(["docker", "run", "alpine"])
        with pytest.raises(PermissionError):
            guardrails.validate_command(["docker", "image", "inspect", "alpine"])
    finally:
        subprocess.run = orig_run
        subprocess.Popen = orig_popen
        if hasattr(subprocess, "_original_run"):
            delattr(subprocess, "_original_run")
        if hasattr(subprocess, "_original_popen"):
            delattr(subprocess, "_original_popen")


def test_gemini_chat_plugin_unsandboxed_and_sandboxed_contract(monkeypatch):
    import ast

    plugins_dir = PROJECT_ROOT / "plugins"
    monkeypatch.setattr("core.plugin_loader.get_plugin_enabled", lambda _name: True)
    registry = discover_plugins(plugins_dir, core_tool_names=set(), logger=lambda _m: None)

    opened: list[bool] = []
    fake_player = SimpleNamespace(show_gemini_chat=lambda: opened.append(True))
    out = registry.run("gemini_chat", {"action": "open"}, player=fake_player)
    assert opened == [True]
    assert "Opened the separate Gemini chat window." in out

    # Every sandboxed=True plugin must declare PLUGIN without unguarded direct player.<method>()
    for rec in registry._plugins.values():
        if not rec.sandboxed:
            continue
        tree = ast.parse(Path(rec.file).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "run":
                arg_names = [a.arg for a in node.args.args]
                if "player" in arg_names:
                    # Verify 'player' default is None when declared
                    idx = arg_names.index("player")
                    defaults_offset = len(arg_names) - len(node.args.defaults)
                    assert idx >= defaults_offset, (
                        f"{rec.name}: sandboxed run() must default player=None"
                    )
                    default_node = node.args.defaults[idx - defaults_offset]
                    assert isinstance(default_node, ast.Constant) and default_node.value is None, (
                        f"{rec.name}: sandboxed run() must default player=None"
                    )


def test_crit04_zip_slip_rename_traversal_and_code_helper_paths(monkeypatch, tmp_path):
    import zipfile

    from actions import code_helper, file_controller, file_processor

    # 1. Zip-Slip in file_processor(_process_archive extract)
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    dest = tmp_path / "out"
    res = file_processor._process_archive(evil_zip, "extract", {"destination": str(dest)})
    assert "Extract failed:" in res
    assert not (tmp_path / "escape.txt").exists()

    # Valid zip still extracts cleanly
    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("sub/hello.txt", "ok")
    res_ok = file_processor._process_archive(good_zip, "extract", {"destination": str(dest)})
    assert res_ok.startswith("Extracted to:")
    assert (dest / "sub" / "hello.txt").read_text(encoding="utf-8") == "ok"

    # 2. rename_file blocks path traversal in new_name
    sample = tmp_path / "a.txt"
    sample.write_text("hi", encoding="utf-8")
    monkeypatch.setattr(file_controller, "_is_safe_path", lambda _p: True)
    deny = file_controller.rename_file(str(sample), new_name="../escaped.txt")
    assert "Access denied" in deny
    assert sample.exists()

    # 3. code_helper blocks sensitive config/git files
    cfg_secret = PROJECT_ROOT / "config" / "api_keys.json"
    content, err = code_helper._read_file(str(cfg_secret))
    assert content == "" and "Access denied" in err
    save_err = code_helper._save_file(PROJECT_ROOT / "config" / "injected.py", "print(1)")
    assert "Access denied" in save_err


def test_crit05_corrupt_long_term_memory_not_overwritten(monkeypatch, tmp_path):
    from memory import memory_manager as mm

    mem_path = tmp_path / "long_term.json"
    mem_path.write_text("{corrupt json!!!", encoding="utf-8")
    monkeypatch.setattr(mm, "MEMORY_PATH", mem_path)

    with pytest.raises(RuntimeError, match="Refusing to overwrite"):
        mm.update_memory({"notes": {"k": "v"}})

    # Original corrupt file is preserved and quarantined backup created
    assert mem_path.read_text(encoding="utf-8") == "{corrupt json!!!"
    backups = list(tmp_path.glob("long_term.json.corrupt.*.bak"))
    assert len(backups) >= 1


def test_crit06_browser_automation_close_times_out_without_deadlock():
    from core.browser_automation import BrowserAutomation

    class HangingBackend:
        def start(self):
            pass

        def get_title(self):
            return "ok"

        def close(self):
            time.sleep(4.0)

    ba = BrowserAutomation(backend=HangingBackend())
    assert ba.get_title() == "ok"
    t0 = time.monotonic()
    ba.close(timeout=0.2)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.2
    assert ba._executor is None


def test_sec004_headless_server_port_and_optional_auth(tmp_path):
    from fastapi.testclient import TestClient

    from server.app import DEFAULT_PORT, create_app

    assert DEFAULT_PORT != 8765
    app = create_app(
        database_path=tmp_path / "srv.sqlite3",
        start_background=False,
        api_token="top-secret-token",
    )
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/status").status_code == 401
        assert client.post("/task", json={"task": "hello"}).status_code == 401
        assert client.get("/status", headers={"X-JARVIS-SERVER-TOKEN": "top-secret-token"}).status_code == 200
        created = client.post(
            "/task",
            json={"task": "hello"},
            headers={"Authorization": "Bearer top-secret-token"},
        )
        assert created.status_code == 202


def test_dashboard_upload_route_builds_with_annotated_file(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from dashboard import server as srv_mod

    monkeypatch.setattr(srv_mod, "_derive_key", lambda k: k.encode("utf-8").ljust(32, b"0")[:32])
    srv = srv_mod.DashboardServer()
    srv._uploads_dir = tmp_path
    app = srv._build_app()
    assert app is not None
    with TestClient(app) as client:
        res = client.post("/api/upload", files={"file": ("hello.txt", b"world", "text/plain")})
        assert res.status_code == 401


def test_confirmation_detail_compacts_large_terminal_assistant_code():
    from core.action_loader import _confirmation_detail
    from core.confirm import HUD_DETAIL_LIMIT

    detail = _confirmation_detail(
        "terminal_assistant",
        {
            "action": "create_python",
            "filename": "sun_animation.py",
            "run_after": True,
            "code": "print('hello')\n" * 1000,
        },
    )
    assert len(detail) <= HUD_DETAIL_LIMIT
    assert "sun_animation.py" in detail
    assert "sha256:" in detail
    assert "1000 lines" in detail



