"""P1 backlog of the Plugin Factory: egress allowlist, auto-deprecation, retest, dependents check."""
from __future__ import annotations

import json

import pytest

from core import plugin_manifest
from core.plugin_guard import uses_network, validate_plugin_source
from core.plugin_loader import discover_plugins, set_active_registry
from core.plugin_sandbox import run_sandboxed
from plugins import self_extension
from plugins._plugin_templates import render_template
from tests.test_plugin_factory import _act, _plugin  # noqa: F401  (helpers)

NET_BODY = "import urllib.request\n\n\ndef run(parameters):\n    return urllib.request.Request('http://x.example').full_url\n"


def _net_source(extra: str = "") -> str:
    return ('PLUGIN = {"name": "net_probe", "description": "d", "parameters": {"type": "OBJECT"}' + extra + "}\n" + NET_BODY)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(self_extension, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(self_extension, "SMOKE_TIMEOUT_SEC", 10.0)
    registry = discover_plugins(tmp_path / "plugins", {"core_tool"}, logger=lambda _m: None, cache_path=tmp_path / "c.json")
    set_active_registry(registry)
    yield registry, tmp_path
    set_active_registry(None)


# --------------------------------------------------------------------------- guard: allowed_hosts
def test_new_network_plugins_must_declare_their_hosts():
    assert uses_network(__import__("ast").parse(NET_BODY))
    missing = validate_plugin_source(_net_source(), "net_probe", require_network_declaration=True)
    assert not missing.ok and any("allowed_hosts" in e for e in missing.errors)
    assert validate_plugin_source(_net_source(), "net_probe").ok  # legacy plugins stay loadable
    assert validate_plugin_source(_net_source(', "allowed_hosts": ["api.example.com"]'), "net_probe",
                                  require_network_declaration=True).ok


def test_plugins_without_network_need_no_declaration():
    src = _plugin("quiet_plugin")
    assert validate_plugin_source(src, "quiet_plugin", require_network_declaration=True).ok


@pytest.mark.parametrize("value", ['"api.example.com"', '["bad host"]', '["http://x.com"]', '[1]', str(["a.com"] * 21)])
def test_malformed_allowed_hosts_are_rejected(value):
    assert not validate_plugin_source(_net_source(f', "allowed_hosts": {value}'), "net_probe").ok


@pytest.mark.parametrize("value", ['["*"]', '["*.example.com", "api.example.org"]', "[]"])
def test_valid_allowed_hosts_are_accepted(value):
    assert validate_plugin_source(_net_source(f', "allowed_hosts": {value}'), "net_probe").ok


# --------------------------------------------------------------------------- runtime: egress allowlist
PROBE = ("import socket\n\n\ndef run(parameters):\n    try:\n        socket.getaddrinfo(parameters['host'], 443)\n"
         "    except OSError as exc:\n        return type(exc).__name__\n    return 'resolved'\n")


def _probe(tmp_path, host, allowed):
    plug = tmp_path / "plug"
    plug.mkdir(exist_ok=True)
    path = plug / "probe_plugin.py"
    path.write_text('PLUGIN = {"name": "probe_plugin", "description": "d", "parameters": {"type": "OBJECT"}}\n' + PROBE,
                    encoding="utf-8")
    return run_sandboxed(path, {"host": host}, timeout=20, restricted=True, allowed_hosts=allowed)


def test_empty_allowlist_denies_every_name(tmp_path):
    assert _probe(tmp_path, "example.com", []) == "PermissionError"


def test_allowlist_denies_names_that_are_not_listed(tmp_path):
    assert _probe(tmp_path, "evil.example.net", ["api.example.com"]) == "PermissionError"
    assert _probe(tmp_path, "evil.example.net", ["*.example.com"]) == "PermissionError"


def test_allowlist_lets_listed_names_reach_the_resolver(tmp_path):
    # not resolvable, but past the guard: the error is the resolver's, not a PermissionError
    assert _probe(tmp_path, "api.allowed.invalid", ["api.allowed.invalid"]) != "PermissionError"
    assert _probe(tmp_path, "sub.allowed.invalid", ["*.allowed.invalid"]) != "PermissionError"


def test_wildcard_and_legacy_modes_stay_open(tmp_path):
    assert _probe(tmp_path, "any.allowed.invalid", ["*"]) != "PermissionError"
    assert _probe(tmp_path, "any.allowed.invalid", None) != "PermissionError"


# --------------------------------------------------------------------------- templates
def test_templates_declare_their_hosts():
    api = render_template("api_client", "demo_api", "d", version="1.0.0", base_url="https://api.example.com/v1/x")
    assert '"allowed_hosts": ["api.example.com"]' in api
    scraper = render_template("web_scraper", "demo_scr", "d", version="1.0.0", use_bs4=False)
    assert '"allowed_hosts": ["*"]' in scraper
    assert validate_plugin_source(api, "demo_api", require_network_declaration=True).ok
    assert validate_plugin_source(scraper, "demo_scr", require_network_declaration=True).ok


def test_creating_a_network_plugin_without_hosts_is_refused(env):
    out = _act(action="create_plugin", plugin_name="net_probe", description="d", code=_net_source())
    assert out["ok"] is False and "allowed_hosts" in json.dumps(out)
    ok = _act(action="create_plugin", plugin_name="net_probe", description="d",
              code=_net_source(', "allowed_hosts": ["api.example.com"]'))
    assert ok["ok"], ok
    assert _act(action="list")["plugins"][0]["allowed_hosts"] == ["api.example.com"]


# --------------------------------------------------------------------------- auto-deprecation
CRASHY = ('PLUGIN = {"name": "crashy", "description": "d", "version": "1.0.0", "parameters": {"type": "OBJECT", '
          '"properties": {"mode": {"type": "STRING"}}}}\n\n\ndef run(parameters):\n'
          '    mode = parameters.get("mode", "ok")\n    if mode == "crash":\n        raise RuntimeError("boom")\n'
          '    if mode == "401":\n        return "Error: HTTP 401 Unauthorized"\n    return "fine"\n')


def _call(name, mode):
    return _act(action="call_plugin", plugin_name=name, arguments_json=json.dumps({"mode": mode}))


def test_three_consecutive_crashes_deprecate_the_plugin(env):
    registry, _tmp = env
    assert _act(action="create_plugin", plugin_name="crashy", description="d", code=CRASHY)["ok"]
    first, second = _call("crashy", "crash"), _call("crashy", "crash")
    assert not first["ok"] and not second["ok"] and "auto_deprecated" not in second
    third = _call("crashy", "crash")
    assert third["ok"] is False and third["auto_deprecated"] is True and "rollback" in third["note"]
    assert "crashy" not in registry.auto_generated_names()
    assert _act(action="list")["plugins"][0]["status"] == "deprecated"
    assert _act(action="call_plugin", plugin_name="crashy", arguments_json="{}")["ok"] is False


def test_success_or_reported_errors_reset_the_crash_counter(env):
    registry, _tmp = env
    assert _act(action="create_plugin", plugin_name="crashy", description="d", code=CRASHY)["ok"]
    for _ in range(5):
        _call("crashy", "crash")
        _call("crashy", "crash")
        assert _call("crashy", "ok")["ok"]
    # a plugin-reported error (bad key) is not a crash, however often it happens
    for _ in range(5):
        out = _call("crashy", "401")
        assert out["ok"] is False and "auto_deprecated" not in out
    assert "crashy" in registry.auto_generated_names()


# --------------------------------------------------------------------------- retest
def test_retest_promotes_a_draft_once_the_cause_is_fixed(env, monkeypatch):
    registry, tmp = env
    code = _plugin("keyed", extra='"requires_keys": ["DEMO_API_KEY"],')
    monkeypatch.delenv("DEMO_API_KEY", raising=False)
    created = _act(action="create_plugin", plugin_name="keyed", description="d", code=code)
    assert created["ok"] is False and created["status"] == "draft"
    assert "keyed" not in registry.auto_generated_names()
    monkeypatch.setenv("DEMO_API_KEY", "k-123")
    out = _act(action="retest", plugin_name="keyed")
    assert out["ok"] and out["status"] == "active", out
    assert "keyed" in registry.auto_generated_names()


def test_retest_of_a_live_plugin_does_not_change_its_state(env):
    registry, _tmp = env
    assert _act(action="create_plugin", plugin_name="greeter", description="d", code=_plugin())["ok"]
    out = _act(action="retest", plugin_name="greeter")
    assert out["ok"], out
    assert "greeter" in registry.auto_generated_names()
    assert _act(action="retest", plugin_name="ghost")["ok"] is False


# --------------------------------------------------------------------------- dependents
def _composed(env):
    _registry, tmp = env
    assert _act(action="create_plugin", plugin_name="base_plugin", description="d", code=_plugin("base_plugin"))["ok"]
    dependent = _plugin("top_plugin").replace(
        'return "hello "', 'if parameters.get("compose"):\n        from plugins.auto_generated import base_plugin  # noqa: F401\n    return "hello "')
    out = _act(action="create_plugin", plugin_name="top_plugin", description="d", code=dependent)
    assert out["ok"], out
    return tmp


def test_dependents_of_finds_composed_plugins(env):
    tmp = _composed(env)
    folder = tmp / "plugins" / "auto_generated"
    assert plugin_manifest.dependents_of(folder, "base_plugin") == ["top_plugin"]
    assert plugin_manifest.dependents_of(folder, "top_plugin") == []


def test_deprecate_and_remove_are_refused_while_others_import_the_plugin(env):
    registry, _tmp = _env = env
    _composed(_env)
    for action in ("deprecate", "remove_plugin"):
        out = _act(action=action, plugin_name="base_plugin")
        assert out["ok"] is False and out["dependents"] == ["top_plugin"], out
        assert "base_plugin" in registry.auto_generated_names()
    forced = _act(action="deprecate", plugin_name="base_plugin", force=True)
    assert forced["ok"] and "base_plugin" not in registry.auto_generated_names()
    assert _act(action="remove_plugin", plugin_name="top_plugin")["ok"]
    assert _act(action="remove_plugin", plugin_name="base_plugin")["ok"]


def test_forcing_a_parent_out_deprecates_its_dependents_instead_of_leaving_them_broken(env):
    registry, _tmp = _env = env
    _composed(_env)
    forced = _act(action="deprecate", plugin_name="base_plugin", force=True)
    assert forced["ok"] and forced["cascaded"] == ["top_plugin"], forced
    assert "top_plugin" not in registry.auto_generated_names()
    states = {p["name"]: p["status"] for p in _act(action="list")["plugins"]}
    assert states["top_plugin"] == "deprecated" and states["base_plugin"] == "deprecated"
    assert _act(action="rollback", plugin_name="base_plugin")["ok"]
    assert _act(action="rollback", plugin_name="top_plugin")["ok"]
    assert {"base_plugin", "top_plugin"} <= registry.auto_generated_names()
