"""Phase 5 regression tests for the 6 core operational mechanics."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

# ---------------------------------------------------------------------------
# BATCH 1 — Screen reading & Chrome semantic automation
# ---------------------------------------------------------------------------


def test_screen_processor_structured_context_and_cache(monkeypatch):
    from actions import screen_processor

    screen_processor.clear_frame_cache()
    calls = {"grab": 0}
    rgb = bytes([120, 130, 140]) * (40 * 20)

    def fake_grab(mode="screen"):
        calls["grab"] += 1
        return (
            rgb,
            (40, 20),
            {"left": 0, "top": 0, "width": 40, "height": 20},
            {"title": "VS Code", "box": [0, 0, 40, 20]},
        )

    monkeypatch.setattr(screen_processor, "_grab_screen_shot", fake_grab)
    monkeypatch.setattr(screen_processor, "_TESSERACT", True)
    monkeypatch.setattr(
        screen_processor,
        "_extract_ocr_from_image",
        lambda _img, _mon, min_confidence=45.0: [
            screen_processor.OCRText("Submit", 92.0, (5, 5, 20, 10)),
        ],
    )

    first = screen_processor.capture_screen_context(mode="active_window")
    assert first["ok"] is True
    assert first["cached"] is False
    assert first["active_window"]["title"] == "VS Code"
    assert first["resolution"] == {"width": 40, "height": 20}
    assert first["ocr_text"] == "Submit"
    assert first["timestamp"]
    assert first["image_bytes"]

    second = screen_processor.capture_screen_context(mode="active_window")
    assert second["cached"] is True
    assert calls["grab"] == 2  # hash comparison avoids re-running OCR/compression


def test_screen_processor_camera_releases_handle_on_error(monkeypatch):
    from actions import screen_processor

    released = {"count": 0}

    class FakeCap:
        def isOpened(self):
            return True

        def read(self):
            raise RuntimeError("camera read failure")

        def release(self):
            released["count"] += 1

    monkeypatch.setattr(screen_processor, "_CV2", True)
    monkeypatch.setattr(screen_processor, "_get_camera_index", lambda: 0)
    monkeypatch.setattr(screen_processor, "_cv2_backend", lambda: 0)
    monkeypatch.setattr(screen_processor.cv2, "VideoCapture", lambda idx, be: FakeCap())

    with pytest.raises(RuntimeError, match="camera read failure"):
        screen_processor._capture_camera()
    assert released["count"] == 1


def test_browser_control_url_safety_blocks_dangerous_schemes(monkeypatch):
    from actions import browser_control

    assert browser_control._validate_navigation_url("example.com") == "https://example.com"
    assert browser_control._validate_navigation_url("http://localhost:8000") == "http://localhost:8000"

    for bad in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "data:text/html,hi", "chrome://settings"):
        with pytest.raises(ValueError, match="Blocked unsafe URL"):
            browser_control._validate_navigation_url(bad)
        res = browser_control._open_native(bad, None)
        assert res.startswith("Blocked unsafe URL")


def test_browser_control_blocks_ssrf_private_and_metadata_targets(monkeypatch):
    from actions import browser_control

    monkeypatch.delenv("JARVIS_BROWSER_ALLOW_PRIVATE_NETWORK", raising=False)
    for blocked in (
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/",
        "http://10.0.0.1/",
        "http://192.168.1.10/",
        "http://127.0.0.1:8767/",
        "http://[::1]:8768/",
        "http://0.0.0.0/",
        "http://localhost:8767/",
    ):
        with pytest.raises(ValueError, match="Blocked unsafe URL"):
            browser_control._validate_navigation_url(blocked)

    assert browser_control._validate_navigation_url("http://localhost:8000") == "http://localhost:8000"
    assert browser_control._validate_navigation_url("https://example.com") == "https://example.com"

    monkeypatch.setenv("JARVIS_BROWSER_ALLOW_PRIVATE_NETWORK", "1")
    assert browser_control._validate_navigation_url("http://192.168.1.10/") == "http://192.168.1.10/"
    for still_blocked in ("http://169.254.169.254/", "http://metadata.google.internal/"):
        with pytest.raises(ValueError, match="Blocked unsafe URL"):
            browser_control._validate_navigation_url(still_blocked)


def test_browser_control_structured_click_scroll_fill_and_extract_dom():
    from actions import browser_control

    events: list[tuple] = []

    class FakeLocator:
        def __init__(self, name: str, initial: str = ""):
            self.name = name
            self.value = initial

        @property
        def first(self):
            return self

        async def count(self):
            return 1

        async def wait_for(self, state="visible", timeout=8000):
            events.append(("wait_for", self.name, state))

        async def scroll_into_view_if_needed(self):
            events.append(("scroll_into_view", self.name))

        async def click(self, timeout=8000):
            events.append(("click", self.name))

        async def fill(self, val: str):
            self.value = val
            events.append(("fill", self.name, val))

        async def input_value(self):
            return self.value

    class FakeMouse:
        async def wheel(self, dx: int, dy: int):
            events.append(("wheel", dx, dy))

    class FakePage:
        url = "https://example.com/form"
        mouse = FakeMouse()

        async def title(self):
            return "Example Form"

        def get_by_role(self, role: str, name: str = ""):
            return FakeLocator(f"role={role}:{name}")

        def get_by_label(self, label: str, exact: bool = False):
            return FakeLocator(f"label={label}")

        def get_by_placeholder(self, placeholder: str, exact: bool = False):
            return FakeLocator(f"placeholder={placeholder}")

        def get_by_text(self, text: str, exact: bool = False):
            return FakeLocator(f"text={text}")

        def locator(self, sel: str):
            return FakeLocator(f"css={sel}")

        async def evaluate(self, script: str):
            if "innerHeight" in script:
                return 850
            return {
                "url": self.url,
                "title": "Example Form",
                "text_excerpt": "X" * 3500,
                "links": [{"text": "Docs", "href": "https://example.com/docs"}],
                "buttons": ["Save"],
                "inputs": [{"name": "email", "type": "email", "placeholder": "Email"}],
            }

    sess = browser_control._BrowserSession("chrome")
    page = FakePage()

    async def _fake_get_page():
        return page

    sess._get_page = _fake_get_page  # type: ignore[method-assign]

    click_res = asyncio.run(sess.click_structured(role="button", text="Save"))
    assert click_res["ok"] is True
    assert click_res["url_after"] == "https://example.com/form"
    assert click_res["title_after"] == "Example Form"
    assert ("scroll_into_view", "role=button:Save") in events

    scroll_res = asyncio.run(sess.scroll_structured(direction="down", mode="page"))
    assert scroll_res["ok"] is True
    assert ("wheel", 0, 850) in events

    fill_res = asyncio.run(sess.fill_form_structured({"Email": "ada@example.com"}, verify=True))
    assert fill_res["ok"] is True
    assert fill_res["filled"] == ["Email"]
    assert fill_res["failed"] == {}

    dom_res = asyncio.run(sess.extract_dom(max_bytes=1200))
    assert dom_res["ok"] is True
    assert len(json.dumps(dom_res["dom"], ensure_ascii=False).encode("utf-8")) <= 1200


def test_tool_dispatcher_vision_busy_resets_on_timeout(monkeypatch):
    from types import SimpleNamespace

    from runtime import tool_dispatcher

    live = SimpleNamespace(
        _vision_busy=False,
        _vision_last_time=0.0,
        _vision_cam_active=False,
        _pending_vision=None,
        ui=SimpleNamespace(start_camera_stream=lambda: None),
    )

    def timeout_capture():
        raise TimeoutError("capture timeout")

    monkeypatch.setattr(
        "runtime.tool_dispatcher._main",
        lambda: SimpleNamespace(
            _lazy=lambda name: timeout_capture if name == "_capture_screen" else None
        ),
    )
    with pytest.raises(TimeoutError, match="capture timeout"):
        asyncio.run(
            tool_dispatcher._handle_screen_process(
                live, SimpleNamespace(id="t1"), {"angle": "screen"}, lambda _t: None, None,
            )
        )
    assert live._vision_busy is False


# ---------------------------------------------------------------------------
# BATCH 2 — Python syntax/verify/fix loop & terminal structured diagnostics
# ---------------------------------------------------------------------------


def test_dev_agent_verify_and_fix_python_cycle(tmp_path, monkeypatch):
    from actions import dev_agent

    proj = tmp_path / "sample_proj"
    proj.mkdir()
    script = proj / "main.py"
    script.write_text("def greet(:\n    return 1\n", encoding="utf-8")

    monkeypatch.setattr(dev_agent, "_docker_sandbox_available", lambda _img: False)

    blocked = dev_agent.verify_and_fix_python_project(
        proj, ["main.py"], "python main.py", confirm_run=False,
    )
    assert blocked["ok"] is False
    assert blocked["syntax_ok"] is False
    assert blocked["syntax_errors"][0]["line"] == 1

    # Valid syntax still fails closed when confirm_run=False
    script.write_text("print('hi')\n", encoding="utf-8")
    blocked_exec = dev_agent.verify_and_fix_python_project(
        proj, ["main.py"], "python main.py", confirm_run=False,
    )
    assert blocked_exec["ok"] is False
    assert "explicit user confirmation" in blocked_exec["error"]

    # Broken -> syntax fix -> runtime error -> runtime fix -> success
    script.write_text("def run():\n    return 1 / 0\nprint(run())\n", encoding="utf-8")
    stages: list[str] = []

    def fixer(*, attempt: int, stage: str, errors: list, traceback_summary: str) -> None:
        stages.append(stage)
        script.write_text("print('phase5-python-ok')\n", encoding="utf-8")

    fixed = dev_agent.verify_and_fix_python_project(
        proj, ["main.py"], "python main.py",
        fix_callback=fixer, max_attempts=3, confirm_run=True,
    )
    assert fixed["ok"] is True
    assert fixed["syntax_ok"] is True
    assert fixed["exit_code"] == 0
    assert "phase5-python-ok" in fixed["stdout"]
    assert fixed["files_written"] == ["main.py"]
    assert stages == ["runtime"]


def test_terminal_exec_structured_payload_cwd_and_timeout(tmp_path):
    from actions import terminal_exec
    from core.terminal_agent import CommandBlocked, TerminalAgent

    sub = tmp_path / "workdir"
    sub.mkdir()
    old_cwd = terminal_exec.get_session_cwd()
    try:
        resolved = terminal_exec.set_session_cwd(sub)
        assert resolved == sub.resolve()
        res = terminal_exec.run("echo hello-phase5", timeout=5)
        assert res["ok"] is True
        assert res["exit_code"] == 0
        assert res["policy_decision"] == "allowed"
        assert res["truncated"] is False
        assert res["duration_ms"] >= 0.0
        assert res["cwd"] == str(sub.resolve())
        assert "hello-phase5" in res["stdout"]
    finally:
        terminal_exec.set_session_cwd(None)
        assert terminal_exec.get_session_cwd() == old_cwd

    blocked = terminal_exec.run("rm -rf /")
    assert blocked["ok"] is False
    assert blocked["policy_decision"] == "blocked"
    assert blocked["reason"]

    agent = TerminalAgent(database_path=tmp_path / "term.db")
    with pytest.raises(CommandBlocked, match="Hard-blocked"):
        agent.execute("rm -rf /")
    out = agent.execute("echo ok-agent", cwd=sub)
    assert out.return_code == 0
    assert out.policy_decision == "allowed"
    assert out.cwd == str(sub.resolve())


# ---------------------------------------------------------------------------
# BATCH 3 — Web search canonicalization, deduplication & verifiable sources
# ---------------------------------------------------------------------------


def test_web_search_canonicalization_dedup_fallback_and_sources(monkeypatch):
    from actions import web_search

    assert (
        web_search.canonicalize_url("https://Example.COM/docs?utm_source=x&q=1&fbclid=abc#frag")
        == "https://example.com/docs?q=1"
    )
    assert web_search.canonicalize_url("javascript:alert(1)") is None
    assert web_search.canonicalize_url("file:///etc/passwd") is None

    raw = [
        {"title": "Docs [v1]", "url": "https://example.com/docs?utm_campaign=a", "body": "First"},
        {"title": "Docs dup", "url": "https://EXAMPLE.com/docs?gclid=99", "body": "Duplicate"},
        {"title": "Bad", "url": "javascript:void(0)", "body": "Unsafe"},
        {"title": "Python Release", "url": "https://www.python.org/downloads/", "body": "Official"},
    ]
    norm = web_search.normalize_search_results("python docs", raw, provider="ddg")
    assert len(norm["results"]) == 2
    assert norm["results"][0]["domain"] == "example.com"
    assert norm["results"][0]["fetched_at"]

    md = web_search.format_verifiable_sources(norm["results"])
    assert "**Fonti verificabili:**" in md
    assert "[Docs v1 (example.com)](https://example.com/docs)" in md
    assert "[Python Release (www.python.org)](https://www.python.org/downloads/)" in md

    # Ordered fallback: Gemini fails -> DDG succeeds cleanly with sources
    monkeypatch.setattr(
        web_search,
        "_gemini_search_with_sources",
        lambda _q: (_ for _ in ()).throw(RuntimeError("429 quota exhausted")),
    )
    monkeypatch.setattr(
        web_search,
        "_ddg_search",
        lambda _q, max_results=6: [
            {"title": "FastAPI Docs", "href": "https://fastapi.tiangolo.com/?utm_source=test", "body": "Guide"}
        ],
    )
    text_out = web_search.web_search({"query": "fastapi docs"})
    assert "**Fonti verificabili:**" in text_out
    assert "[FastAPI Docs (fastapi.tiangolo.com)](https://fastapi.tiangolo.com)" in text_out

    struct = json.loads(web_search.web_search({"query": "fastapi docs", "structured": True}))
    assert struct["provider"] == "ddg"
    assert len(struct["results"]) == 1

    # Graceful total network failure returns structured error instead of crashing
    monkeypatch.setattr(web_search, "_ddg_search", lambda _q, max_results=6: [])
    failed = web_search.search_web_structured("offline test")
    assert failed["provider"] == "none"
    assert failed["results"] == []
    assert failed["error"]


# ---------------------------------------------------------------------------
# BATCH 4 — MCP retries/circuit breaker, Connector health, DPAPI & destructive gate
# ---------------------------------------------------------------------------


def test_http_mcp_invoker_retries_503_and_trips_circuit_breaker():
    import requests

    from core.mcp_transport import CircuitBreaker, HttpMcpInvoker, McpTransportError

    class FakeResponse:
        def __init__(self, status_code: int, body: dict | str, headers: dict | None = None):
            self.status_code = status_code
            self._body = body
            self.headers = headers or {}
            self.text = body if isinstance(body, str) else json.dumps(body)

        def iter_lines(self, decode_unicode: bool = True):
            return iter(self.text.splitlines())

        def close(self):
            pass

    calls = {"n": 0}
    sleeps: list[float] = []

    class FakeSession:
        def post(self, url, json=None, headers=None, timeout=None, stream=True):
            calls["n"] += 1
            if calls["n"] == 1:
                raise requests.Timeout("timed out")
            if calls["n"] == 2:
                return FakeResponse(503, "temporarily busy", headers={"Retry-After": "0.1"})
            return FakeResponse(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": json.get("id") if isinstance(json, dict) else None,
                    "result": {"content": [{"type": "text", "text": "ok"}]},
                },
            )

    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout_sec=30.0)
    inv = HttpMcpInvoker(
        "https://mcp.example.com/rpc",
        token_getter=lambda: "super-secret-oauth-tok",
        session=FakeSession(),
        max_retries=2,
        backoff_base_sec=0.05,
        circuit_breaker=breaker,
        sleep_fn=sleeps.append,
    )
    res = inv("srv.echo", {"x": 1})
    assert "ok" in res or "Done" in res
    assert calls["n"] == 5
    assert len(sleeps) == 2

    # Now fail until circuit opens and verify secret redaction + fast failure
    class FailingSession:
        def post(self, url, json=None, headers=None, timeout=None, stream=True):
            calls["n"] += 1
            return FakeResponse(500, "err for super-secret-oauth-tok")

    inv._http = FailingSession()
    inv._max_retries = 0
    with pytest.raises(McpTransportError) as e1:
        inv._post({"jsonrpc": "2.0", "id": 9, "method": "ping", "params": {}})
    assert "super-secret-oauth-tok" not in str(e1.value)
    with pytest.raises(McpTransportError):
        inv._post({"jsonrpc": "2.0", "id": 10, "method": "ping", "params": {}})
    assert breaker.state == "open"
    before = calls["n"]
    hc = inv.health_check()
    assert hc["state"] == "unreachable"
    assert hc["circuit"] == "open"
    assert calls["n"] == before  # fast-fail without network call


def test_connectors_health_check_dpapi_and_mcp_destructive_block(tmp_path):
    from core.action_loader import ActionRecord, ActionRegistry
    from core.audit_log import AuditLog
    from core.connectors import (
        ConnectorDescriptor,
        ConnectorRegistry,
        resolve_oauth_client_secret,
    )
    from core.mcp_server import McpServer
    from core.secret_store import SecretStore

    class XorBackend:
        def protect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x33 for b in data)

        def unprotect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x33 for b in data)

    store = SecretStore(tmp_path / "secrets.json", XorBackend())
    store.set("connector:gh:client_secret", "dpapi-client-secret")
    assert resolve_oauth_client_secret(store, "connector:gh", "UNUSED_ENV") == "dpapi-client-secret"

    reg = ConnectorRegistry(
        tmp_path / "conn_state.json",
        store,
        AuditLog(tmp_path / "audit.jsonl"),
    )
    d_ready = ConnectorDescriptor(
        id="local-ok", name="Local OK", type="local-mcp", transport="stdio",
        auth="none", scopes=["r"], tool_refs={"local.ping": "r"},
    )
    d_missing = ConnectorDescriptor(
        id="oauth-need", name="OAuth Need", type="remote-mcp", transport="streamable-http",
        auth="oauth2", endpoint="https://api.example.com/mcp", scopes=["r"],
    )

    def local_invoker(_ref, _args):
        return "pong"

    local_invoker.health_check = lambda: {
        "state": "ready", "latency_ms": 1.5, "last_error": "", "circuit": "closed",
    }
    reg.register(d_ready, invoker=local_invoker)
    reg.register(d_missing)
    report = {item["id"]: item for item in reg.health_check()}
    assert report["local-ok"]["state"] == "ready"
    assert report["oauth-need"]["state"] == "missing_auth"
    assert "dpapi-client-secret" not in json.dumps(report)

    # McpServer must exclude both destructive risk_class and destructive capabilities.effects
    actions = ActionRegistry({}, logger=lambda _m: None)
    actions._actions["safe_read"] = ActionRecord(
        name="safe_read", description="read", parameters={"type": "OBJECT", "properties": {}},
        risk_class="read", handler=lambda p: "ok", valid=True,
    )
    actions._actions["nuke_tool"] = ActionRecord(
        name="nuke_tool", description="nuke", parameters={"type": "OBJECT", "properties": {}},
        risk_class="destructive", handler=lambda p: "boom", valid=True,
    )
    actions._actions["masked_destructive"] = ActionRecord(
        name="masked_destructive", description="masked", parameters={"type": "OBJECT", "properties": {}},
        risk_class="write", handler=lambda p: "boom",
        capabilities=SimpleNamespace(effects=("destructive",)), valid=True,
    )
    mcp = McpServer(actions, allow_write=True)
    names = {t["name"] for t in mcp.tools()}
    assert names == {"safe_read"}


def test_tool_server_health_endpoint(tmp_path, monkeypatch):
    import urllib.request

    from core import tool_server
    from core.secret_store import SecretStore

    class MemBackend:
        def protect(self, d):
            return d

        def unprotect(self, d):
            return d

    store = SecretStore(tmp_path / "secrets.json", MemBackend())
    store.set(tool_server.TOKEN_SECRET_NAME, "health-tok")
    rt = SimpleNamespace(
        secrets=store,
        audit=SimpleNamespace(record=lambda **kw: None),
        connectors=SimpleNamespace(health_check=lambda: [{"id": "demo", "state": "ready"}]),
    )
    monkeypatch.setattr(tool_server, "get_runtime", lambda: rt)
    srv = tool_server.serve("127.0.0.1", 0)
    port = srv.server_address[1]
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/health",
            headers={"X-JARVIS-TOKEN": "health-tok", "Host": f"127.0.0.1:{port}"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert payload["ok"] is True
        assert payload["tools_count"] > 0
        assert payload["connectors_health"] == [{"id": "demo", "state": "ready"}]
    finally:
        srv.shutdown()
        srv.server_close()


def test_browser_control_screenshot_path_validation_and_subprocess_guards(monkeypatch, tmp_path):
    import asyncio
    import subprocess
    from pathlib import Path

    from actions import browser_control as bc
    from core import guardrails

    called_paths: list[str] = []

    class FakePage:
        def is_closed(self):
            return False

        async def screenshot(self, path: str, full_page: bool = False):
            called_paths.append(path)

    sess = bc._BrowserSession("chrome")
    fake_page = FakePage()

    async def _fake_get_page():
        return fake_page

    monkeypatch.setattr(sess, "_get_page", _fake_get_page)

    bad_cfg = asyncio.run(sess.screenshot(str(Path(__file__).resolve().parents[1] / "config" / "api_keys.json")))
    assert "error" in bad_cfg.lower() and called_paths == []

    bad_ext = asyncio.run(sess.screenshot(str(tmp_path / "evil.exe")))
    assert "extension" in bad_ext.lower() and called_paths == []

    ok_target = tmp_path / "shot.png"
    ok_res = asyncio.run(sess.screenshot(str(ok_target)))
    assert "Screenshot saved:" in ok_res
    assert called_paths == [str(ok_target.resolve())]

    orig_run = subprocess.run
    orig_popen = subprocess.Popen
    guardrails.install_subprocess_guards()
    launched: list[list[str]] = []
    try:
        class FakeProc:
            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        def fake_popen(cmd, *a, **kw):
            launched.append(list(cmd))
            return FakeProc()

        monkeypatch.setattr(subprocess, "_original_popen", fake_popen)
        fake_chrome = tmp_path / "chrome.exe"
        fake_chrome.write_text("", encoding="utf-8")
        monkeypatch.setattr(bc, "_resolve_browser", lambda _name: {"exe": str(fake_chrome)})
        out_open = bc._open_native("https://example.com", "chrome")
        assert "Opened in chrome" in out_open

        if bc._OS == "Windows":
            bc._magnifier_process = None
            assert "activated" in bc._control_windows_magnifier(True).lower()
            bc._magnifier_process = None
        assert any("chrome.exe" in c[0] for c in launched)
    finally:
        subprocess.run = orig_run
        subprocess.Popen = orig_popen
        if hasattr(subprocess, "_original_run"):
            delattr(subprocess, "_original_run")
        if hasattr(subprocess, "_original_popen"):
            delattr(subprocess, "_original_popen")


def test_connector_health_unreachable_streamable_http_and_mcp_retry_headers(tmp_path):
    from core.audit_log import AuditLog
    from core.connectors import ConnectorDescriptor, ConnectorRegistry
    from core.mcp_transport import HttpMcpInvoker
    from core.secret_store import SecretStore

    class MemBackend:
        def protect(self, d):
            return d

        def unprotect(self, d):
            return d

    store = SecretStore(tmp_path / "secrets.json", MemBackend())
    reg = ConnectorRegistry(tmp_path / "conn.json", store, AuditLog(tmp_path / "audit.jsonl"))
    reg.register(
        ConnectorDescriptor(
            id="remote-no-inv",
            name="Remote No Invoker",
            type="remote-mcp",
            transport="streamable-http",
            auth="none",
            endpoint="https://example.com/mcp",
        )
    )
    report = {item["id"]: item for item in reg.health_check()}
    assert report["remote-no-inv"]["state"] == "unreachable"
    assert report["remote-no-inv"]["last_error"] == "no transport attached"

    seen_auth: list[str] = []
    tokens = iter(["tok-1", "tok-2"])

    class FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body
            self.headers = {"Content-Type": "application/json"}
            self.text = json.dumps(body)

        def iter_lines(self, decode_unicode=True):
            raw = json.dumps(self._body)
            return iter([raw if decode_unicode else raw.encode("utf-8")])

        def close(self):
            pass

    class FakeSession:
        def __init__(self):
            self.calls = 0

        def post(self, _url, json=None, headers=None, timeout=None, stream=True):
            self.calls += 1
            seen_auth.append((headers or {}).get("Authorization", ""))
            if self.calls == 1:
                return FakeResp(503, {"error": "busy"})
            return FakeResp(200, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "pong"}]}})

    inv = HttpMcpInvoker(
        "https://example.com/mcp",
        token_getter=lambda: next(tokens),
        tool_map={"ping": "ping"},
        session=FakeSession(),
        sleep_fn=lambda _s: None,
        max_retries=1,
    )
    inv._session_id = "sess-1"
    inv._initialized = True
    res = inv("ping", {})
    assert res == "pong"
    assert seen_auth == ["Bearer tok-1", "Bearer tok-2"]


def test_screen_processor_atomic_config_and_max_width_validation(monkeypatch, tmp_path):
    from actions import screen_processor as sp

    cfg_path = tmp_path / "api_keys.json"
    cfg_path.write_text('{"gemini_api_key": "keep-me"}', encoding="utf-8")
    monkeypatch.setattr(sp, "_CONFIG_PATH", cfg_path)
    sp._save_config_key("camera_index", 2)
    saved = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert saved == {"gemini_api_key": "keep-me", "camera_index": 2}

    with pytest.raises(ValueError, match="max_width"):
        sp.capture_screen_context(max_width=0)
    with pytest.raises(ValueError, match="max_width"):
        sp.capture_screen_context(max_width=True)


def test_web_search_research_price_and_compare_respect_timeouts(monkeypatch):
    import time as _time

    from actions import web_search as ws

    def slow_gemini(_q: str) -> str:
        _time.sleep(1.5)
        return "too late"

    monkeypatch.setattr(ws, "_gemini_search", slow_gemini)
    monkeypatch.setattr(
        ws,
        "_ddg_search",
        lambda q, max_results=6: [{"title": "DDG", "href": "https://example.com", "body": f"ok:{q}"}],
    )

    t0 = _time.monotonic()
    res_research = ws.web_search({"query": "quantum", "mode": "research", "timeout": 0.1})
    elapsed = _time.monotonic() - t0
    assert elapsed < 0.9
    assert "ok:quantum" in res_research

    res_price = ws.web_search({"query": "laptop", "mode": "price", "timeout": 0.1})
    assert "laptop" in res_price

    res_cmp = ws.web_search({"items": ["A", "B"], "aspect": "speed", "mode": "compare", "timeout": 0.1})
    assert "Comparison" in res_cmp and "A" in res_cmp and "B" in res_cmp

