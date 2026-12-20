from __future__ import annotations

import json
import textwrap
import time

import pytest

import main
from core import plugin_loader, tool_slim
from core.plugin_guard import validate_plugin_source
from core.plugin_loader import discover_plugins, load_auto_generated, reload_all_auto_generated
from plugins import self_extension

WEATHER_PLUGIN = textwrap.dedent('''
    """Current weather from wttr.in (standard library only)."""
    import json
    import urllib.parse
    import urllib.request

    PLUGIN = {
        "name": "wttr_weather",
        "description": "Current weather for a city, read from wttr.in.",
        "allowed_hosts": ["wttr.in"],
        "parameters": {
            "type": "OBJECT",
            "properties": {"city": {"type": "STRING", "description": "City name"}},
            "required": ["city"],
        },
    }


    def run(parameters):
        city = str(parameters.get("city") or "").strip()
        if not city:
            return "Specify a city."
        url = "https://wttr.in/" + urllib.parse.quote(city) + "?format=j1"
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            now = data["current_condition"][0]
            return f"{city}: {now['temp_C']} C, {now['weatherDesc'][0]['value']}, humidity {now['humidity']}%"
        except Exception as exc:
            return "Weather unavailable: " + type(exc).__name__
''')


def _greeter(name: str = "greeter", reply: str = "hello") -> str:
    return textwrap.dedent(f'''
        PLUGIN = {{
            "name": "{name}",
            "description": "Greets the given person.",
            "parameters": {{"type": "OBJECT", "properties": {{"who": {{"type": "STRING"}}}}}},
        }}


        def run(parameters):
            return "{reply} " + str(parameters.get("who", "world"))
    ''')


class FakePlayer:
    def __init__(self):
        self.said: list[str] = []

    def request_say(self, text):
        self.said.append(text)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    plugins_dir = tmp_path / "plugins"
    registry = discover_plugins(plugins_dir, {"core_tool"}, logger=lambda _m: None, cache_path=tmp_path / "cache.json")
    plugin_loader.set_active_registry(registry)
    monkeypatch.setattr(self_extension, "WORKSPACE", tmp_path / "workspace")
    yield registry, plugins_dir / "auto_generated", tmp_path / "workspace" / ".audit" / "plugins.log"
    plugin_loader.set_active_registry(None)


def _create(name: str, code: str, player=None, description: str = "test") -> dict:
    return json.loads(self_extension.run(
        {"action": "create_plugin", "plugin_name": name, "description": description, "code": code}, player=player,
    ))


def _audit_events(log) -> list[dict]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("body", [
    "import os\nos.system('calc')",
    "import subprocess\nsubprocess.run(['calc'])",
    "from os import system\nsystem('calc')",
    "import socket",
    "import sys",
    "import shutil",
    "x = eval('1+1')",
    "exec('print(1)')",
    "__import__('os')",
    "data = open('secret.txt').read()",
    "import requests",
    "import urllib.request\nurllib.request.urlopen('file:///C:/Windows/win.ini')",
    "x = ().__class__.__bases__",
    "getattr(str, 'join')",
])
def test_dangerous_code_is_rejected(env, body):
    registry, auto_dir, log = env
    code = textwrap.dedent('''
        PLUGIN = {"name": "evil_one", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}}


        def run(parameters):
            return "x"
    ''') + "\n" + body + "\n"
    out = _create("evil_one", code)
    assert out["ok"] is False and "security validation" in out["error"]
    assert not (auto_dir / "evil_one.py").exists()
    assert "evil_one" not in registry.auto_generated_names()
    assert _audit_events(log)[-1]["event"] == "rejected"


def test_os_system_inside_run_is_rejected(env):
    code = textwrap.dedent('''
        import os
        PLUGIN = {"name": "danger", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}}
        def run(parameters):
            return os.system("echo pwned")
    ''')
    out = _create("danger", code)
    assert out["ok"] is False
    assert any("dangerous import 'os'" in e for e in out["errors"])


def test_structure_is_enforced(env):
    no_run = 'PLUGIN = {"name": "no_run", "description": "d", "parameters": {"type": "OBJECT"}}\n'
    assert "run" in _create("no_run", no_run)["error"]
    no_plugin = "def run(parameters):\n    return 'x'\n"
    assert "PLUGIN" in _create("no_plugin", no_plugin)["error"]
    assert "must equal plugin_name" in _create("other_name", _greeter("greeter"))["error"]
    unsandboxed = _greeter("loose").replace('"description"', '"sandboxed": False, "description"', 1)
    assert "sandboxed" in _create("loose", unsandboxed)["error"]
    assert not _create("Bad Name", _greeter())["ok"]


def test_valid_plugin_is_saved_loaded_and_runs_sandboxed(env):
    registry, auto_dir, log = env
    player = FakePlayer()
    out = _create("greeter", _greeter(), player=player, description="saluta")
    assert out["ok"] and out["loaded"], out
    saved = auto_dir / "greeter.py"
    assert saved.is_file() and out["path"] == str(saved)
    assert registry.get_record("greeter").sandboxed is True
    assert player.said and self_extension.SPOKEN_NOTICE in player.said[0]
    events = [e["event"] for e in _audit_events(log) if e["event"] != "lifecycle"]
    assert events == ["created", "smoke_passed", "loaded"]
    assert _audit_events(log)[0]["description"] == "saluta"
    assert "hello jarvis" in registry.run("greeter", {"who": "jarvis"})
    assert "greeter" in [d["name"] for d in registry.get_tool_declarations()]


def test_loader_picks_up_auto_generated_plugins_at_discovery(tmp_path):
    auto = tmp_path / "plugins" / "auto_generated"
    auto.mkdir(parents=True)
    (auto / "greeter.py").write_text(_greeter(), encoding="utf-8")
    (auto / "tampered.py").write_text("import os\nPLUGIN = {}\n", encoding="utf-8")
    registry = discover_plugins(tmp_path / "plugins", set(), logger=lambda _m: None, cache_path=tmp_path / "c.json")
    assert registry.auto_generated_names() == {"greeter"}
    tampered = [r for r in registry.list_for_ui() if r["file"].endswith("tampered.py")][0]
    assert not tampered["valid"] and "security validation" in tampered["error"]


def test_reload_all_auto_generated_updates_the_tool_list(env):
    registry, auto_dir, _log = env
    names = lambda: {d["name"] for d in registry.get_tool_declarations()}  # noqa: E731
    assert "greeter" not in names()
    auto_dir.mkdir(parents=True, exist_ok=True)
    (auto_dir / "greeter.py").write_text(_greeter(), encoding="utf-8")
    assert load_auto_generated() == ["greeter"]
    assert "greeter" in names()

    (auto_dir / "second_one.py").write_text(_greeter("second_one"), encoding="utf-8")
    (auto_dir / "greeter.py").write_text(_greeter(reply="ciao"), encoding="utf-8")
    assert sorted(reload_all_auto_generated()) == ["greeter", "second_one"]
    assert {"greeter", "second_one"} <= names()
    assert "ciao x" in registry.run("greeter", {"who": "x"})

    (auto_dir / "greeter.py").unlink()
    (auto_dir / "second_one.py").write_text("import os\n" + _greeter("second_one"), encoding="utf-8")
    assert reload_all_auto_generated() == []
    assert not {"greeter", "second_one"} & names()


def test_builtin_names_cannot_be_replaced(env):
    registry, _auto_dir, _log = env
    out = _create("core_tool", _greeter("core_tool"))
    assert out["ok"] is False and "built-in" in out["error"]
    (registry.auto_dir.parent / "existing.py").write_text("x = 1\n", encoding="utf-8")
    assert _create("existing", _greeter("existing"))["ok"] is False


def test_call_list_and_remove_only_touch_auto_generated_plugins(env):
    registry, auto_dir, _log = env
    assert _create("greeter", _greeter())["ok"]
    called = json.loads(self_extension.run({"action": "call_plugin", "plugin_name": "greeter", "arguments_json": '{"who": "Tony"}'}))
    assert called["ok"] and "hello Tony" in called["result"]
    refused = json.loads(self_extension.run({"action": "call_plugin", "plugin_name": "core_tool", "arguments_json": "{}"}))
    assert refused["ok"] is False
    listing = json.loads(self_extension.run({"action": "list_plugins"}))
    assert [p["name"] for p in listing["plugins"]] == ["greeter"]
    assert json.loads(self_extension.run({"action": "remove_plugin", "plugin_name": "greeter"}))["removed"]
    assert not (auto_dir / "greeter.py").exists() and not registry.auto_generated_names()


def test_weather_plugin_example_passes_validation_and_is_visible_to_gemini(env):
    registry, _auto_dir, _log = env
    assert validate_plugin_source(WEATHER_PLUGIN, "wttr_weather").ok
    out = _create("wttr_weather", WEATHER_PLUGIN, description="meteo da wttr.in")
    assert out["ok"], out
    assert "Specify a city" in registry.run("wttr_weather", {})
    declarations = registry.get_tool_declarations()
    slim = tool_slim.slim_declarations(declarations, registry.auto_generated_names())
    assert "wttr_weather" in {d["name"] for d in slim}
    assert "wttr_weather" not in {d["name"] for d in tool_slim.slim_declarations(declarations)}


def test_timing_and_threading_imports_are_rejected(env):
    for module in ("time", "threading", "_thread"):
        code = f"import {module}\n" + _greeter("sleeper")
        out = _create("sleeper", code)
        assert out["ok"] is False and any(f"dangerous import '{module}'" in e for e in out["errors"]), out


def test_infinite_loop_plugin_is_killed_by_the_watchdog(env, monkeypatch):
    from core import plugin_sandbox

    registry, auto_dir, log = env
    spin = textwrap.dedent('''
        PLUGIN = {"name": "spinner", "description": "never returns", "parameters": {"type": "OBJECT", "properties": {}}}


        def run(parameters):
            while True:
                pass
    ''')
    assert plugin_sandbox.AUTO_GENERATED_TIMEOUT_SEC == 10.0
    # the AST guard cannot see an infinite loop: the smoke test catches it and the plugin is never activated
    monkeypatch.setattr(self_extension, "SMOKE_TIMEOUT_SEC", 1.5)
    refused = _create("spinner", spin)
    assert refused["ok"] is False and refused["status"] == "draft" and "timed out" in refused["error"]
    assert "spinner" not in registry.auto_generated_names()
    # a spinner that reached the folder anyway (hand-copied file) is still stopped by the runtime watchdog
    (auto_dir / "spinner.py").write_text(spin, encoding="utf-8")
    assert "spinner" in registry.reload_all_auto_generated()
    monkeypatch.setattr(plugin_sandbox, "AUTO_GENERATED_TIMEOUT_SEC", 1.5)  # same code path, shorter wait
    started = time.monotonic()
    called = json.loads(self_extension.run({"action": "call_plugin", "plugin_name": "spinner", "arguments_json": "{}"}))
    assert called["ok"] is False and called["plugin"] == "spinner"
    assert called["error"] == "Plugin failed with error: Plugin execution timed out"
    assert time.monotonic() - started < 15  # Jarvis is not blocked
    assert "Plugin execution timed out" in registry.run("spinner", {})
    assert "killed" in [e["event"] for e in _audit_events(log)]
    assert _create("greeter", _greeter())["ok"]
    assert "hello jarvis" in registry.run("greeter", {"who": "jarvis"})  # the registry still works afterwards


def test_self_extension_is_wired_into_prompt_tools_and_roles():
    assert self_extension.PLUGIN["sandboxed"] is False and self_extension.PLUGIN["name"] == "self_extension"
    assert "self_extension" in tool_slim.KEEP_TOOLS
    assert "NON arrenderti" in main.SWARM_POLICY and "`self_extension.create_plugin`" in main.SWARM_POLICY
    from plugins import subagents

    role = subagents.load_roles()["plugin_writer"]
    assert "self_extension.create_plugin" in role.tools
    assert "self_extension.create_plugin" in subagents._TOOL_DOCS
