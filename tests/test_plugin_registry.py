from core import plugin_registry


def _fake_free_ram(monkeypatch, gb):
    monkeypatch.setattr(plugin_registry, "free_ram_gb", lambda: gb)


def test_low_free_ram_forces_sequential_execution(monkeypatch):
    monkeypatch.delenv(plugin_registry.MIN_FREE_RAM_ENV, raising=False)
    _fake_free_ram(monkeypatch, 0.5)
    workers, reason = plugin_registry.parallel_workers(4)
    assert workers == 1 and "sequentially" in reason


def test_enough_ram_or_unknown_ram_keeps_parallelism(monkeypatch):
    monkeypatch.delenv(plugin_registry.MIN_FREE_RAM_ENV, raising=False)
    _fake_free_ram(monkeypatch, 16.0)
    assert plugin_registry.parallel_workers(4) == (4, "")
    _fake_free_ram(monkeypatch, None)
    assert plugin_registry.parallel_workers(3) == (3, "")


def test_threshold_is_configurable_by_environment(monkeypatch):
    _fake_free_ram(monkeypatch, 4.0)
    monkeypatch.setenv(plugin_registry.MIN_FREE_RAM_ENV, "8")
    assert plugin_registry.parallel_workers(2)[0] == 1
    monkeypatch.setenv(plugin_registry.MIN_FREE_RAM_ENV, "1")
    assert plugin_registry.parallel_workers(2) == (2, "")


def test_role_tools_are_read_from_the_role_files(tmp_path):
    (tmp_path / "reader.md").write_text("# Reader\n\n## Tools\n- `web_search`\n- read_file\n\n## Rules\n- x\n", encoding="utf-8")
    assert plugin_registry.tools_for_role("reader", tmp_path) == ("web_search", "read_file")
    assert plugin_registry.is_tool_allowed("reader", "web_search", tmp_path)
    assert not plugin_registry.is_tool_allowed("reader", "delete_file", tmp_path)
    assert plugin_registry.tools_for_role("unknown", tmp_path) == ()
    assert "implementer" in plugin_registry.role_tools()
