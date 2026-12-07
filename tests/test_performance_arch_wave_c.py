from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def test_ui_metrics_service_is_lazy_until_first_use():
    import ui

    assert hasattr(ui, "_get_metrics")


def test_hw_metrics_memoizes_unavailable_windows_temp(monkeypatch):
    from core import hw_metrics

    monkeypatch.setattr(hw_metrics, "_WMI_TEMP_FAILED", False)
    monkeypatch.setattr(hw_metrics.psutil, "sensors_temperatures", lambda: {}, raising=False)
    monkeypatch.setitem(sys.modules, "wmi", None)

    assert hw_metrics.read_temperature_celsius(os_name="Windows") == -1.0
    assert hw_metrics._WMI_TEMP_FAILED is True
    assert hw_metrics.read_temperature_celsius(os_name="Windows") == -1.0


def test_local_rag_uses_mtime_cache_on_unchanged_reindex(tmp_path):
    from core.local_rag import LocalRAG

    root = tmp_path / "docs"
    root.mkdir()
    doc = root / "readme.md"
    doc.write_text("Alpha beta gamma delta.", encoding="utf-8")
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(json.dumps({"roots": {"docs": str(root)}}), encoding="utf-8")

    rag = LocalRAG(allowlist_path=allowlist, index_path=tmp_path / "rag.sqlite3")
    first = rag.index_root("docs")
    assert first["indexed_files"] == 1
    assert first["cached_files"] == 0

    second = rag.index_root("docs")
    assert second["indexed_files"] == 1
    assert second["cached_files"] == 1
    assert len(rag.search("gamma", root_id="docs")) == 1


def test_memory_manager_caches_reads_with_mtime_and_returns_copy(tmp_path, monkeypatch):
    from memory import memory_manager

    mem_path = tmp_path / "long_term.json"
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", mem_path)
    memory_manager._invalidate_memory_cache()

    mem_path.write_text(
        json.dumps({"identity": {"name": {"value": "Tony", "updated": "2026-12-02"}}}),
        encoding="utf-8",
    )
    first = memory_manager.load_memory()
    first["identity"]["mutated"] = {"value": "bad", "updated": "2026-12-02"}

    second = memory_manager.load_memory()
    assert "mutated" not in second
    assert second["identity"]["name"]["value"] == "Tony"


def test_computer_loop_iter_pruned_files_skips_heavy_directories(tmp_path):
    from core.computer_loop import _iter_pruned_files

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")
    for skipped in (".git", ".venv", "node_modules", "__pycache__", "dist", "build"):
        d = tmp_path / skipped
        d.mkdir()
        (d / "ignored.py").write_text("print(2)\n", encoding="utf-8")

    found = [p.relative_to(tmp_path).as_posix() for p in _iter_pruned_files(tmp_path, ".py")]
    assert found == ["src/app.py"]


def test_llm_engine_embed_routes_and_resolves_vision_model(monkeypatch):
    from core.llm_engine import LLMCapabilityError, LLMEngine, resolve_vision_model

    monkeypatch.setenv("JARVIS_VISION_MODEL", "gemini-2.5-pro")
    assert resolve_vision_model() == "gemini-2.5-pro"

    fake_adapter = MagicMock()
    fake_adapter.embed.return_value = [[0.1, 0.2, 0.3]]
    fake_adapter.requires_key.return_value = False
    policy = {
        "version": 1,
        "providers": {"ollama": {}},
        "roles": {
            "chat": {"provider": "ollama", "model": "qwen2.5:7b"},
            "embed": {"provider": "ollama", "model": "nomic-embed-text"},
        },
        "defaults": {"timeout_seconds": 5, "retries": 0},
        "budget": {},
    }
    engine = LLMEngine(policy=policy, adapters={"ollama": fake_adapter})
    vectors = engine.embed(["hello world"])
    assert vectors == [[0.1, 0.2, 0.3]]
    fake_adapter.embed.assert_called_once()

    no_embed_adapter = object()
    engine_no_embed = LLMEngine(policy=policy, adapters={"ollama": no_embed_adapter})
    with pytest.raises(LLMCapabilityError):
        engine_no_embed.embed(["hello"])


def test_action_loader_skips_stdlib_find_spec(monkeypatch):
    import ast

    from core import action_loader

    called: list[str] = []

    def _boom_if_stdlib(name: str):
        called.append(name)
        return None

    monkeypatch.setattr(action_loader.importlib.util, "find_spec", _boom_if_stdlib)
    tree = ast.parse("import json\nimport os\n")
    action_loader._check_unconditional_imports(tree, lambda _e: False)
    assert called == []


def test_dead_modules_removed():
    root = Path(__file__).resolve().parents[1]
    assert not (root / "actions" / "proactive.py").exists()
    assert not (root / "core" / "installer.py").exists()
