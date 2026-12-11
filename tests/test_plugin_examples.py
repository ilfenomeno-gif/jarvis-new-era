from __future__ import annotations

import importlib.util
import io
import json
import urllib.error

import pytest

from core.plugin_loader import _system_snapshot, discover_plugins, set_active_registry
from plugins import self_extension
from tests.plugin_examples_catalog import CATALOG, archive, sha256


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(self_extension, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(self_extension, "SMOKE_TIMEOUT_SEC", 15.0)
    registry = discover_plugins(tmp_path / "plugins", {"core_tool"}, logger=lambda _m: None, cache_path=tmp_path / "c.json")
    set_active_registry(registry)
    yield registry, tmp_path
    set_active_registry(None)


def _module(name, tmp_path):
    path = tmp_path / f"{name}.py"
    path.write_text(CATALOG[name][2], encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", list(CATALOG))
def test_every_example_passes_guard_smoke_test_and_goes_active(name, env):
    registry, _tmp = env
    result = self_extension.create_plugin(name, CATALOG[name][1], CATALOG[name][2])
    assert result["ok"] and result["status"] == "active", result
    assert name in registry.auto_generated_names()


def test_archive_writes_the_sources_with_a_stable_hash(tmp_path):
    paths = archive(tmp_path / "out")
    assert {p.stem for p in paths} == set(CATALOG)
    for path in paths:
        assert sha256(path.read_text(encoding="utf-8")) == sha256(CATALOG[path.stem][2])


def test_crypto_url_structure_and_retry_on_429(tmp_path, monkeypatch):
    mod = _module("crypto_price_plugin", tmp_path)
    url = mod.run({"coin": "ETH", "currency": "EUR", "dry_run": True})
    assert url == "https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=eur"
    assert mod.run({"coin": "bad coin!"}).startswith("Error: invalid coin")
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)
        return io.BytesIO(b'{"bitcoin": {"usd": 64000}}')

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod.run({}) == "bitcoin = 64000 USD"
    assert len(calls) == 3

    def always_429(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(mod.urllib.request, "urlopen", always_429)
    assert "HTTP 429" in mod.run({})


def test_csv_analyzer_operations(tmp_path):
    mod = _module("csv_analyzer_plugin", tmp_path)
    csv_text = "nome,qty\nbolt,3\nnut,5"
    assert mod.run({"content": csv_text}) == "rows=2 columns=2 (nome, qty); numeric: qty"
    assert "sum=8" in mod.run({"content": csv_text, "operation": "stats"})
    assert mod.run({"content": csv_text, "operation": "head", "limit": 1}) == "nome=bolt, qty=3"
    assert mod.run({"content": ""}).startswith("Error")
    assert mod.run({"content": "a;b\n1;2", "operation": "stats"}).count("count=1") == 2


def test_json_cleaner_trims_casts_and_dedupes(tmp_path):
    mod = _module("json_cleaner_plugin", tmp_path)
    dirty = json.dumps([{"id": " 2 ", "name": " Bob "}, {"id": 1, "name": "Alice"}, {"id": "2", "name": "Bob"}])
    assert json.loads(mod.run({"data": dirty})) == [{"id": 2, "name": "Bob"}, {"id": 1, "name": "Alice"}]
    assert len(json.loads(mod.run({"data": dirty, "operation": "dedupe"}))) == 3
    ordered = json.loads(mod.run({"data": mod.run({"data": dirty}), "operation": "sort", "key": "id"}))
    assert [r["id"] for r in ordered] == [1, 2]
    assert mod.run({"data": "{}"}).startswith("Error")


def test_health_check_reads_the_injected_system_snapshot(tmp_path):
    mod = _module("health_check_plugin", tmp_path)
    system = {"cpu_percent": 95.0, "cpu_count": 8, "ram_total_gb": 16, "ram_available_gb": 8, "ram_percent": 50.0,
              "disk_total_gb": 500, "disk_free_gb": 100, "disk_percent": 80.0}
    assert "[WARNING]" in mod.run({"_system": system, "metric": "cpu"})
    assert mod.run({"_system": system, "metric": "disk"}).startswith("Disk 80.0%")
    assert mod.run({"_system": {k: v for k, v in system.items() if k != "disk_percent"}}).startswith("Error")
    assert mod.run({}).startswith("Error")


def test_loader_snapshot_includes_disk_usage():
    snapshot = _system_snapshot()
    assert "error" in snapshot or {"disk_total_gb", "disk_free_gb", "disk_percent"} <= set(snapshot)


def test_headline_scraper_extracts_h1_h2_without_network(tmp_path, monkeypatch):
    mod = _module("headline_scraper_plugin", tmp_path)
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    html = "<h1>Main <b>title</b></h1><h2>Two</h2><h3>skip</h3><h2>  Three  </h2>"
    assert mod.run({"html": html}) == "h1: Main title\nh2: Two\nh2: Three"
    assert mod.run({"html": html, "limit": 1}) == "h1: Main title"
    assert mod.run({"url": "http://localhost/x"}).startswith("Error: private")
    assert mod.run({"html": "<p>none</p>"}).startswith("(no h1/h2")
