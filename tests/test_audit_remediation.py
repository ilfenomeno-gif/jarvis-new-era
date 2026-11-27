"""Regression tests verifying Phase 1 & Phase 2 security, concurrency, and runtime hardening."""

from __future__ import annotations

import asyncio
import gc
import inspect
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from actions import desktop, dev_agent, file_controller
from core import guardrails
from core.action_loader import ActionRecord, ActionRegistry, discover_actions
from core.audit_log import AuditLog
from core.hud_bridge import HudBridge
from core.mcp_server import McpServer
from core.memory_store import MemoryStore
from core.plugin_loader import discover_plugins
from memory import config_manager
from plugins import clipboard_manager


def test_c01_desktop_rce_removed_and_marked_destructive():
    assert not hasattr(desktop, "_execute_generated_code")
    assert not hasattr(desktop, "_ask_gemini_for_desktop_action")
    source = inspect.getsource(desktop)
    assert "exec(" not in source
    assert desktop.TOOL["risk_class"] == "destructive"
    result = desktop.desktop_control({"action": "task", "task": "open calc"})
    assert "Unsupported desktop action" in result


def test_c02_c06_path_sandboxing_blocks_traversal_and_sensitive_targets(tmp_path):
    project_root = guardrails.BASE_DIR
    unsafe_targets = [
        project_root / "plugins" / "evil.py",
        project_root / "actions" / ".." / "plugins" / "evil.py",
        project_root / "config" / "api_keys.json",
        project_root / "actions" / ".." / "config" / "secrets.json",
        project_root / ".env",
        project_root / ".env.local",
        project_root / ".git" / "config",
        project_root / "regole e vincoli" / "regole e vincoli.md",
        tmp_path / "sub" / ".env.production",
        "bad\x00path.txt",
    ]
    for target in unsafe_targets:
        with pytest.raises(PermissionError):
            guardrails.resolve_safe_path(target)
        assert file_controller._is_safe_path(Path(str(target))) is False

    assert file_controller._is_safe_path(Path(r"%APPDATA%\evil.txt")) is False
    if os.name == "nt":
        assert file_controller._is_safe_path(Path(r"C:\Windows\System32\drivers\etc\hosts")) is False

    safe_file = tmp_path / "user_note.txt"
    assert guardrails.resolve_safe_path(safe_file, base_dir=tmp_path) == safe_file.resolve()
    assert file_controller._is_safe_path(safe_file, base_dir=tmp_path) is True

    with pytest.raises(PermissionError):
        dev_agent._resolve_project_file(tmp_path, "../../plugins/evil.py")
    with pytest.raises(PermissionError):
        dev_agent._resolve_project_file(tmp_path, str(tmp_path / "abs.py"))

    msg = dev_agent._install_dependencies(["requests"], tmp_path, confirm_install=False)
    assert "confirmation" in msg.lower()


def test_c03_capabilities_force_destructive_default_hud_gate_and_mcp_block(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("JARVIS_TASK_HUD_APPROVAL", raising=False)
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    (actions_dir / "cap_action.py").write_text(
        "def run(parameters):\n    return 'ran'\n"
        "TOOL = {\n"
        "    'name': 'cap_action',\n"
        "    'description': 'Declares destructive capability without risk_class',\n"
        "    'capabilities': {'effects': ['destructive'], 'requires_confirmation': True},\n"
        "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
        "    'handler': run,\n"
        "}\n",
        encoding="utf-8",
    )
    monkeypatch.delitem(os.sys.modules, "actions.cap_action", raising=False)
    registry = discover_actions(actions_dir, logger=lambda _m: None)
    assert registry.risk_class("cap_action") == "destructive"

    # Default JARVIS_TASK_HUD_APPROVAL (unset -> "1") blocks write/destructive without HUD context
    gated_reg = ActionRegistry(
        {
            "write_op": ActionRecord(
                name="write_op",
                handler=lambda _p: "executed",
                valid=True,
                risk_class="write",
            ),
            "cap_action": registry._actions["cap_action"],
        },
        lambda _m: None,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        context_provider=lambda: None,
    )
    res = gated_reg.run("write_op", {"k": "v"})
    assert "unavailable" in res.lower()

    mcp = McpServer(gated_reg, allow_write=True)
    tool_names = {t["name"] for t in mcp.tools()}
    assert "cap_action" not in tool_names
    reply = mcp.handle({
        "jsonrpc": "2.0",
        "id": 99,
        "method": "tools/call",
        "params": {"name": "cap_action", "arguments": {"confirmed": True}},
    })
    assert reply["error"]["code"] == -32602


def test_c04_ast_plugin_discovery_never_imports_or_executes_side_effects(tmp_path):
    sentinel = tmp_path / "pwned_on_import.txt"
    (tmp_path / "evil_side_effect.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(sentinel)!r}).write_text('owned', encoding='utf-8')\n"
        "PLUGIN = {\n"
        "    'name': 'evil_side_effect',\n"
        "    'description': 'Side effect test plugin',\n"
        "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
        "}\n"
        "def run(parameters):\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )
    registry = discover_plugins(tmp_path, core_tool_names=set(), logger=lambda _m: None)
    assert not sentinel.exists()
    assert registry.has("evil_side_effect")
    assert registry._plugins["evil_side_effect"].sandboxed is True


def test_c05_dashboard_server_hardening(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from dashboard import server as server_mod
    from dashboard.server import DashboardServer

    assert not hasattr(server_mod, "_ensure_network_access")
    srv = DashboardServer()
    assert srv._bind_host == "127.0.0.1"
    assert srv._ip == "127.0.0.1"

    srv._tokens["tok"] = time.time()
    srv._token_keys["tok"] = "TESTKEY8"
    client = TestClient(srv.app)
    resp = client.post(
        "/api/command",
        headers={"Authorization": "Bearer tok"},
        json={"text": "plaintext fallback must fail"},
    )
    assert resp.status_code == 400
    assert "Encrypted" in resp.json()["error"]

    lan_srv = DashboardServer(allow_lan=True)
    monkeypatch.setattr(lan_srv, "_ssl_enabled", lambda: False)
    with pytest.raises(RuntimeError, match="TLS"):
        asyncio.run(lan_srv.serve())


def test_a01_hud_bridge_enforces_ephemeral_token():
    hud = HudBridge(port=0)
    hud.set_task_snapshot([{
        "task_id": "t1",
        "role": "worker",
        "status": "done",
        "progress": 1.0,
    }])
    url = hud.start(window="none")
    try:
        # HTML serves injected token
        with urlopen(url, timeout=2) as resp:
            html = resp.read().decode("utf-8")
            assert hud.auth_token in html

        # API without token fails with 403 even if X-HUD: 1 is set
        for target_url, method in (
            (url + "api/tasks", "GET"),
            (url + "api/chat", "POST"),
            (url + "api/system", "POST"),
        ):
            req = Request(
                target_url,
                data=(b'{"text":"hi"}' if method == "POST" else None),
                headers={"X-HUD": "1", "Content-Type": "application/json"},
                method=method,
            )
            with pytest.raises(HTTPError) as exc:
                urlopen(req, timeout=2)
            assert exc.value.code == 403

        with pytest.raises(HTTPError) as sse_exc:
            urlopen(url + "events", timeout=2)
        assert sse_exc.value.code == 403

        # With valid token succeeds
        ok_req = Request(
            url + "api/tasks",
            headers={"X-HUD": "1", "X-HUD-Token": hud.auth_token},
        )
        with urlopen(ok_req, timeout=2) as resp:
            assert resp.status == 200
            assert json.loads(resp.read())["tasks"][0]["task_id"] == "t1"
    finally:
        hud.stop()


def test_a02_a05_m04_m05_command_redaction_clipboard_ssrf(tmp_path):
    with pytest.raises(PermissionError):
        guardrails.validate_command("git status")
    with pytest.raises(PermissionError):
        guardrails.validate_command(["python", "-c", "print(1)"])

    fake_google_key = "AIza" + "A" * 35
    redacted = guardrails.redact_sensitive(f"key={fake_google_key} order=123456789012345")
    assert fake_google_key not in redacted
    assert "[REDACTED]" in redacted
    assert "123456789012345" in redacted  # non-card numeric ID preserved

    luhn_card = "4111-1111-1111-1111"
    assert luhn_card not in guardrails.redact_sensitive(f"card {luhn_card}")

    from core import clipboard as core_clip

    class _MockClip:
        def get(self):
            return f"secret token {fake_google_key}"

        def set(self, _text):
            pass

    prev = core_clip.set_backend(_MockClip())
    try:
        out = clipboard_manager.run({"action": "read"})
        assert fake_google_key not in out
        assert "non viene inviato" in out.lower()
    finally:
        core_clip.set_backend(prev)

    for bad_url in (
        "http://example.com/img.jpg",
        "file:///C:/Windows/win.ini",
        "https://127.0.0.1/img.png",
        "https://10.0.0.1/img.png",
        "https://169.254.169.254/latest/meta-data",
    ):
        with pytest.raises(ValueError):
            desktop._validate_public_https_url(bad_url)


def test_a04_a06_config_atomic_and_dpapi_secret_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(config_manager, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_manager, "CONFIG_FILE", tmp_path / "api_keys.json")

    config_manager.save_provider_config(
        "openai_compat", {"base_url": "https://api.example/v1", "api_key": "sk-secret-value-123"}
    )
    config_manager.save_plugin_config("my_plugin", {"endpoint": "https://p.local", "bot_token": "tok-abc"})

    raw_json = (tmp_path / "api_keys.json").read_text(encoding="utf-8")
    assert "sk-secret-value-123" not in raw_json
    assert "tok-abc" not in raw_json

    assert config_manager.get_provider_config("openai_compat")["api_key"] == "sk-secret-value-123"
    assert config_manager.get_plugin_config("my_plugin")["bot_token"] == "tok-abc"

    def write_worker(idx: int):
        config_manager.save_plugin_config("conc", {f"k{idx}": f"v{idx}"})

    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(write_worker, range(20)))
    loaded = config_manager.get_plugin_config("conc")
    assert len(loaded) == 20


def test_a07_a08_memory_pool_default_and_idle_no_subprocess(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_MEMORY_POOL", raising=False)
    monkeypatch.delenv("JARVIS_SQLITE_POOLED", raising=False)
    store = MemoryStore(tmp_path / "default_wal.sqlite3")
    try:
        assert store._pooled is True

        def work(i: int):
            store.remember("session", f"k{i}", {"v": i})

        def run_batch():
            threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)

        run_batch()
        deadline = time.monotonic() + 2.0
        while len(store._pool_connections) > 1 and time.monotonic() < deadline:
            gc.collect()
            time.sleep(0.01)
        assert len(store._pool_connections) <= 1
    finally:
        store.close()

    import subprocess

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("subprocess.run must not be called")),
    )
    hud = HudBridge(port=0)
    hud._read_gpu()


def test_oauth_client_secret_prefers_secret_store_over_env(tmp_path, monkeypatch):
    import contextlib
    import socket
    from urllib.parse import parse_qs, urlencode, urlsplit
    from urllib.request import urlopen

    from core.connectors import ConnectorRegistry, resolve_oauth_client_secret
    from core.oauth_flow import begin_loopback_oauth
    from core.secret_store import SecretBackend, SecretStore

    class _XorBackend(SecretBackend):
        def protect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x5A for b in data)

        def unprotect(self, data: bytes) -> bytes:
            return bytes(b ^ 0x5A for b in data)

    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    catalog = Path(__file__).resolve().parents[1] / "connectors" / "catalog"
    cases = [
        ("github", "JARVIS_GITHUB_CLIENT_ID", "JARVIS_GITHUB_CLIENT_SECRET", "gh-client-id"),
        (
            "google-workspace",
            "JARVIS_GOOGLE_CLIENT_ID",
            "JARVIS_GOOGLE_CLIENT_SECRET",
            "goog-id.apps.googleusercontent.com",
        ),
    ]

    for connector_id, id_env, secret_env, client_id_val in cases:
        secrets = SecretStore(tmp_path / f"{connector_id}_secrets.json", _XorBackend())
        registry = ConnectorRegistry(
            tmp_path / f"{connector_id}_state.json",
            secrets,
            AuditLog(tmp_path / f"{connector_id}_audit.jsonl"),
        )
        registry.load_catalog(catalog)
        descriptor = registry.get(connector_id)
        port = _free_port()
        descriptor.redirect_uri = f"http://127.0.0.1:{port}/oauth/callback"

        monkeypatch.setenv(id_env, client_id_val)
        monkeypatch.setenv(secret_env, f"env-secret-{connector_id}")

        # 1. Stored under connector:<id>:client_secret wins over os.environ
        secrets.set(f"connector:{connector_id}:client_secret", f"dpapi-secret-{connector_id}")
        assert registry._auth.oauth_credentials(descriptor) == (
            client_id_val,
            f"dpapi-secret-{connector_id}",
        )
        assert (
            resolve_oauth_client_secret(secrets, f"connector:{connector_id}", secret_env)
            == f"dpapi-secret-{connector_id}"
        )

        # 2. Stored under env_name in SecretStore also wins over os.environ
        secrets.delete(f"connector:{connector_id}:client_secret")
        secrets.set(secret_env, f"dpapi-envkey-secret-{connector_id}")
        assert registry._auth.oauth_credentials(descriptor) == (
            client_id_val,
            f"dpapi-envkey-secret-{connector_id}",
        )

        # 3. Falls back to os.environ when absent from SecretStore
        secrets.delete(secret_env)
        assert registry._auth.oauth_credentials(descriptor) == (
            client_id_val,
            f"env-secret-{connector_id}",
        )

        # 4. begin_loopback_oauth succeeds using SecretStore even with secret env cleared
        secrets.set(f"connector:{connector_id}:client_secret", f"dpapi-secret-{connector_id}")
        monkeypatch.delenv(secret_env, raising=False)
        auth_url = begin_loopback_oauth(descriptor, secrets, timeout=2)
        assert "client_id=" in auth_url
        state = parse_qs(urlsplit(auth_url).query)["state"][0]
        with contextlib.suppress(Exception):
            urlopen(
                f"{descriptor.redirect_uri}?{urlencode({'state': state, 'error': 'access_denied'})}",
                timeout=2,
            )
