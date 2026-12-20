from __future__ import annotations

import json
import textwrap

import pytest

from core import env_secrets, plugin_deps, plugin_manifest
from core.plugin_guard import validate_plugin_source
from core.plugin_loader import discover_plugins, set_active_registry
from core.plugin_sandbox import run_sandboxed
from plugins import self_extension
from plugins._plugin_templates import KINDS, choose_template, render_template


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DEMO_API_KEY", raising=False)
    monkeypatch.setattr(self_extension, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(self_extension, "SMOKE_TIMEOUT_SEC", 10.0)
    registry = discover_plugins(tmp_path / "plugins", {"core_tool"}, logger=lambda _m: None, cache_path=tmp_path / "c.json")
    set_active_registry(registry)
    yield registry, tmp_path
    set_active_registry(None)


def _act(**params) -> dict:
    player = params.pop("player", None)
    return json.loads(self_extension.run(params, player=player))


def _plugin(name="greeter", version="1.0.0", reply="hello", extra="") -> str:
    return textwrap.dedent(f'''
        PLUGIN = {{
            "name": "{name}", "description": "Greets.", "version": "{version}",
            "parameters": {{"type": "OBJECT", "properties": {{"who": {{"type": "STRING"}}}}}},
            {extra}
        }}


        def run(parameters):
            return "{reply} " + str(parameters.get("who", "world"))
    ''')


def _events(tmp_path) -> list[dict]:
    log = tmp_path / "workspace" / ".audit" / "plugins.log"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


class Player:
    def __init__(self):
        self.said, self.asked = [], []

    def request_say(self, text):
        self.said.append(text)

    def plugin_ask_config(self, name, key, on_submit):
        self.asked.append((name, key, on_submit))


# --------------------------------------------------------------------------- templates
@pytest.mark.parametrize("kind", KINDS)
def test_every_template_passes_the_guard_and_its_selftest(kind, tmp_path):
    source = render_template(kind, "demo_tpl", "demo plugin", version="1.0.0", base_url="https://example.com/api",
                             api_key_name="", api_key_param="", use_bs4=False)
    result = validate_plugin_source(source, "demo_tpl")
    assert result.ok, result.errors
    path = tmp_path / "demo_tpl.py"
    path.write_text(source, encoding="utf-8")
    out = run_sandboxed(path, {"selftest": True}, timeout=20)
    assert "error" not in str(out).lower()[:20], out


def test_scraper_with_bs4_needs_the_declared_dependency():
    source = render_template("web_scraper", "demo_scr", "scraper", version="1.0.0", use_bs4=True)
    assert "beautifulsoup4" in source and validate_plugin_source(source, "demo_scr").ok
    assert not validate_plugin_source(source.replace('"beautifulsoup4"', ""), "demo_scr").ok


@pytest.mark.parametrize("description, kind", [
    ("client for a REST API of the weather", "api_client"),
    ("read and summarise CSV and JSON files", "file_processor"),
    ("clean and aggregate data tables", "data_transformer"),
    ("report CPU and RAM usage of the system", "system_info"),
    ("scrape a web page for links", "web_scraper"),
])
def test_template_is_chosen_from_the_description(description, kind):
    assert choose_template(description) == kind


# --------------------------------------------------------------------------- lifecycle
def test_smoke_pass_activates_and_writes_manifest_docs_and_log(env):
    registry, tmp = env
    out = _act(action="create_plugin", plugin_name="greeter", description="greets", code=_plugin())
    assert out["ok"] and out["status"] == "active" and out["version"] == "1.0.0"
    assert "greeter" in registry.auto_generated_names()
    manifest = json.loads((tmp / "plugins" / "auto_generated" / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest["plugins"]["greeter"]
    assert entry["author"] == "Jarvis" and entry["status"] == "active" and entry["versions"][-1]["status"] == "active"
    assert "greeter" in (tmp / "docs" / "auto_generated_plugins.md").read_text(encoding="utf-8")
    transitions = [(e["from_state"], e["to_state"]) for e in _events(tmp) if e["event"] == "lifecycle"]
    assert transitions == [("new", "draft"), ("draft", "testing"), ("testing", "active")]


def test_failing_smoke_leaves_a_draft_and_never_activates(env):
    registry, tmp = env
    bad = _plugin("broken", reply="x").replace('return "x " + str(parameters.get("who", "world"))', "raise ValueError('boom')")
    out = _act(action="create_plugin", plugin_name="broken", description="d", code=bad)
    assert out["ok"] is False and out["status"] == "draft" and "smoke test failed" in out["error"]
    assert "broken" not in registry.auto_generated_names()
    assert not (tmp / "plugins" / "auto_generated" / "broken.py").exists()
    assert list((tmp / "plugins" / "auto_generated" / "_versions" / "broken").glob("draft_*.py"))
    assert any(e["event"] == "smoke_failed" for e in _events(tmp))


def test_failed_upgrade_keeps_the_old_version_and_saves_a_draft(env):
    registry, tmp = env
    assert _act(action="create_plugin", plugin_name="greeter", description="d", code=_plugin())["ok"]
    bad = _plugin(version="2.0.0").replace('return "hello "', "raise RuntimeError('nope')\n    return 'hello '")
    out = _act(action="upgrade", plugin_name="greeter", description="d", code=bad)
    assert out["ok"] is False and out["active_version"] == "1.0.0"
    assert "hello jarvis" in registry.run("greeter", {"who": "jarvis"})
    assert list((tmp / "plugins" / "auto_generated" / "_versions" / "greeter").glob("draft_*.py"))


def test_upgrade_rollback_deprecate_inspect_list_remove(env):
    registry, tmp = env
    _act(action="create_plugin", plugin_name="greeter", description="d", code=_plugin())
    up = _act(action="upgrade", plugin_name="greeter", description="d", code=_plugin(version="1.1.0", reply="ciao"))
    assert up["ok"] and up["version"] == "1.1.0"
    assert "ciao" in registry.run("greeter", {"who": "a"})
    listed = _act(action="list")
    assert [(p["name"], p["version"], p["status"]) for p in listed["plugins"]] == [("greeter", "1.1.0", "active")]
    assert "ciao" in _act(action="inspect", plugin_name="greeter")["source"]
    assert "hello" in _act(action="inspect", plugin_name="greeter", version="1.0.0")["source"]

    back = _act(action="rollback", plugin_name="greeter")
    assert back["ok"] and back["version"] == "1.0.0" and back["rolled_back_from"] == "1.1.0"
    assert "hello" in registry.run("greeter", {"who": "a"})

    dep = _act(action="deprecate", plugin_name="greeter")
    assert dep["ok"] and "greeter" not in registry.auto_generated_names()
    assert _act(action="list")["plugins"][0]["status"] == "deprecated"
    assert _act(action="rollback", plugin_name="greeter")["ok"]

    assert _act(action="remove_plugin", plugin_name="greeter")["ok"]
    assert not (tmp / "plugins" / "auto_generated" / "greeter.py").exists()
    assert _act(action="inspect", plugin_name="greeter")["ok"] is False
    assert not plugin_manifest.can_transition("removed", "active")
    assert not plugin_manifest.can_transition("active", "testing")


def test_rollback_without_a_previous_version_is_refused(env):
    _act(action="create_plugin", plugin_name="greeter", description="d", code=_plugin())
    assert _act(action="rollback", plugin_name="greeter")["ok"] is False


# --------------------------------------------------------------------------- composition
def test_composition_allows_only_known_auto_generated_plugins():
    code = "from plugins.auto_generated import http_plugin\n" + _plugin("weather_plugin")
    assert validate_plugin_source(code, "weather_plugin", known_plugins={"http_plugin"}).ok
    assert not validate_plugin_source(code, "weather_plugin", known_plugins=set()).ok
    assert not validate_plugin_source(code, "weather_plugin", known_plugins={"weather_plugin"}).ok
    assert not validate_plugin_source("from plugins import subagents\n" + _plugin(), "greeter", known_plugins={"subagents"}).ok


# --------------------------------------------------------------------------- dependencies
def test_failed_dependency_install_returns_an_alternative(env, monkeypatch):
    registry, tmp = env
    monkeypatch.setattr(plugin_deps, "ensure_dependencies", lambda pkgs, **kw: plugin_deps.DepsResult(
        ok=False, installed=[], failed=list(pkgs), alternatives=["use urllib instead"], error="no network"))
    code = _plugin("needs_dep", extra='"dependencies": ["beautifulsoup4"],')
    out = _act(action="create_plugin", plugin_name="needs_dep", description="d", code=code)
    assert out["ok"] is False and out["status"] == "draft" and out["alternatives"]
    assert "needs_dep" not in registry.auto_generated_names()


def test_scraper_falls_back_to_the_stdlib_parser_when_bs4_cannot_be_installed(env, monkeypatch):
    registry, tmp = env
    monkeypatch.setattr(plugin_deps, "ensure_dependencies", lambda pkgs, **kw: plugin_deps.DepsResult(
        ok=False, installed=[], failed=list(pkgs), alternatives=["html.parser"], error="no network"))
    out = _act(action="create_plugin", plugin_name="page_scraper", description="scrape a web page",
               template="web_scraper", template_options={"use_bs4": True})
    assert out["ok"], out
    assert "html.parser" in out["notes"][0]
    source = _act(action="inspect", plugin_name="page_scraper")["source"]
    assert "from bs4" not in source and "beautifulsoup4" not in source


def test_ensure_dependencies_uses_the_isolated_venv(tmp_path):
    import subprocess

    calls = []

    def runner(cmd, timeout):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    result = plugin_deps.ensure_dependencies(["beautifulsoup4"], root=tmp_path, runner=runner)
    assert result.ok and result.installed == ["beautifulsoup4"]
    assert any("venv" in c for c in calls[0]) and plugin_deps.VENV_DIRNAME in calls[0][-1]
    assert any("pip" in c for c in calls[-1]) and "beautifulsoup4==4.15.0" in calls[-1]

    def failing(cmd, timeout):
        return subprocess.CompletedProcess(cmd, 1 if "pip" in cmd else 0, "", "no network")

    bad = plugin_deps.ensure_dependencies(["beautifulsoup4"], root=tmp_path, runner=failing)
    assert not bad.ok and bad.failed == ["beautifulsoup4"] and bad.alternatives
    assert not plugin_deps.ensure_dependencies(["requests"], root=tmp_path, runner=runner).ok


# --------------------------------------------------------------------------- API keys
def test_missing_key_keeps_a_draft_asks_the_user_and_configure_activates(env):
    registry, tmp = env
    player = Player()
    code = _plugin("keyed", extra='"requires_keys": ["DEMO_API_KEY"],')
    out = _act(action="create_plugin", plugin_name="keyed", description="weather client", code=code, player=player)
    assert out["ok"] is False and out["needs_config"] == ["DEMO_API_KEY"] and out["status"] == "draft"
    assert any("DEMO_API_KEY" in line and "Vuoi fornirla" in line for line in player.said)
    assert player.asked and player.asked[0][:2] == ("keyed", "DEMO_API_KEY")
    assert "keyed" not in registry.auto_generated_names()

    done = _act(action="configure", plugin_name="keyed", key_name="DEMO_API_KEY", key_value="secret-123")
    assert done["ok"] and done["status"] == "active"
    saved = env_secrets.user_env_path().read_text(encoding="utf-8")
    assert "secret-123" not in saved and "DEMO_API_KEY=b64:" in saved
    assert env_secrets.find_key("DEMO_API_KEY")[0] == "secret-123"
    assert "secret-123" not in (tmp / "workspace" / ".audit" / "plugins.log").read_text(encoding="utf-8")
    assert "keyed" in registry.auto_generated_names()


def test_key_callback_from_the_ui_activates_the_plugin(env):
    registry, _tmp = env
    player = Player()
    _act(action="create_plugin", plugin_name="keyed", description="d",
         code=_plugin("keyed", extra='"requires_keys": ["DEMO_API_KEY"],'), player=player)
    player.asked[0][2]("from-ui")
    import time

    deadline = time.monotonic() + 20
    while "keyed" not in registry.auto_generated_names() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert "keyed" in registry.auto_generated_names()
    assert any("attivato" in s for s in player.said)


def test_configure_rejects_undeclared_keys(env):
    _act(action="create_plugin", plugin_name="greeter", description="d", code=_plugin())
    out = _act(action="configure", plugin_name="greeter", key_name="OTHER_KEY", key_value="x")
    assert out["ok"] is False


def test_loader_injects_config_and_system_snapshot(env):
    registry, _tmp = env
    env_secrets.save_key("DEMO_API_KEY", "k-42")
    code = textwrap.dedent('''
        PLUGIN = {"name": "ctx_probe", "description": "d", "version": "1.0.0", "requires_keys": ["DEMO_API_KEY"],
                  "host_info": True, "parameters": {"type": "OBJECT", "properties": {}}}


        def run(parameters):
            cfg = parameters.get("_config") or {}
            sysinfo = parameters.get("_system") or {}
            return "key=" + str(cfg.get("DEMO_API_KEY")) + " ram=" + str("ram_total_mb" in sysinfo or bool(sysinfo))
    ''')
    assert _act(action="create_plugin", plugin_name="ctx_probe", description="d", code=code)["ok"]
    out = registry.run("ctx_probe", {"_config": {"DEMO_API_KEY": "spoofed"}})
    assert "key=k-42" in out and "ram=True" in out


# --------------------------------------------------------------------------- template end to end
def test_api_client_template_end_to_end_with_key_wizard(env):
    registry, _tmp = env
    player = Player()
    out = _act(action="create_plugin", plugin_name="meteo_plugin", description="weather REST API client",
               template="api_client", player=player,
               template_options={"base_url": "https://api.openweathermap.org/data/2.5/weather",
                                 "api_key_name": "DEMO_API_KEY", "api_key_param": "appid"})
    assert out["needs_config"] == ["DEMO_API_KEY"]
    done = _act(action="configure", plugin_name="meteo_plugin", key_name="DEMO_API_KEY", key_value="abc")
    assert done["ok"] and done["status"] == "active", done
    assert "meteo_plugin" in registry.auto_generated_names()


# --------------------------------------------------------------------------- UI key wizard
def test_chat_stream_plugin_ask_config_submits_the_typed_key(monkeypatch):
    import sys
    import time

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton

    app = QApplication.instance() or QApplication(sys.argv)
    from ui_components.chat_stream import ChatStreamView

    chat = ChatStreamView()
    chat.show()
    received = []
    try:
        chat.plugin_ask_config("meteo_plugin", "DEMO_API_KEY", received.append)
        deadline = time.monotonic() + 5
        while not chat.config_prompts and time.monotonic() < deadline:
            app.processEvents()
        row = chat.config_prompts[0]
        field, button = row.findChild(QLineEdit), row.findChild(QPushButton)
        assert field.echoMode() == QLineEdit.EchoMode.Password
        button.click()
        assert received == []  # an empty value is ignored
        field.setText("  secret-key ")
        button.click()
        assert received == ["secret-key"] and field.text() == ""
    finally:
        chat.close()
        chat.deleteLater()
        app.processEvents()


# --------------------------------------------------------------------------- exact error reporting
def test_api_client_reports_the_exact_http_error(monkeypatch):
    import urllib.error
    import urllib.request

    source = render_template("api_client", "err_probe", "REST API", version="1.0.0",
                             base_url="https://api.example.com/v1", api_key_name="DEMO_API_KEY", api_key_param="appid")
    namespace: dict = {}
    exec(compile(source, "err_probe", "exec"), namespace)  # noqa: S102 - rendered from our own template

    def deny(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", deny)
    assert namespace["run"]({"_config": {"DEMO_API_KEY": "bad"}}) == "Error: HTTP 401 Unauthorized"


def test_call_plugin_failure_is_formatted_unambiguously(env):
    registry, _tmp = env
    code = _plugin("always_401").replace('return "hello " + str(parameters.get("who", "world"))',
                                         'return "Error: HTTP 401 Unauthorized"')
    # no sample args are declared, so the smoke test accepts it; the failure only shows up when the plugin is called
    assert _act(action="create_plugin", plugin_name="always_401", description="d", code=code)["ok"]
    assert "always_401" in registry.auto_generated_names()
    out = _act(action="call_plugin", plugin_name="always_401", arguments_json="{}")
    assert out["ok"] is False
    assert out["error"] == "Plugin failed with error: HTTP 401 Unauthorized"
    assert "HTTP 401" in out["instruction"] and "Do NOT invent" in out["instruction"]


def test_swarm_policy_demands_the_exact_error():
    import main

    assert "DEVI riportare l'errore ESATTO" in main.SWARM_POLICY and "HTTP 401" in main.SWARM_POLICY
