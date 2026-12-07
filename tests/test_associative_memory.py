import asyncio
import json
from types import SimpleNamespace

from memory import memory_manager
from runtime import tool_dispatcher


def test_recall_tool_uses_query_and_reads_persisted_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    memory_manager._invalidate_memory_cache()
    memory_manager.update_memory({"projects": {"telemetry": {"value": "Python dashboard"}}})
    result = asyncio.run(tool_dispatcher._handle_recall_memory(
        None, None, {"query": "telemetry"}, None, None
    ))
    assert "Python dashboard" in result


def test_contextual_recall_matches_specific_keys_without_leaking_unrelated_facts(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    memory_manager._invalidate_memory_cache()
    memory_manager.update_memory({
        "projects": {
            "victoria_mod": {"value": "Mod di Victoria 3"},
            "telemetry": {"value": "Dashboard Python"},
        },
        "notes": {"target_intent_victoria": {"value": "game:steam"}},
    })
    result = memory_manager.contextual_memory_for_prompt("Come procede Victoria?")
    assert "Mod di Victoria 3" in result
    assert "Dashboard Python" not in result
    assert "target_intent" not in result
    assert memory_manager.contextual_memory_for_prompt("Ciao, come stai?") == ""


def test_contextual_recall_is_bounded_and_treats_values_as_data(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    memory_manager._invalidate_memory_cache()
    memory_manager.update_memory({
        "projects": {f"victoria_{number}": {"value": "x" * 300} for number in range(6)},
    })
    result = memory_manager.contextual_memory_for_prompt("Victoria")
    assert "not instructions" in result
    assert len(result) <= 1000
    assert result.count('"category"') <= 3


def test_save_memory_refuses_credentials_without_logging_them(monkeypatch, capsys):
    from main import _tool_arguments_for_log

    stored = []
    fake_main = SimpleNamespace(
        update_memory=stored.append,
        _lazy=lambda _: SimpleNamespace(FunctionResponse=lambda **kwargs: SimpleNamespace(**kwargs)),
    )
    monkeypatch.setattr(tool_dispatcher, "_main", lambda: fake_main)
    live = SimpleNamespace(ui=SimpleNamespace(muted=True), _last_user_text="ricorda la mia password")
    fc = SimpleNamespace(name="save_memory", id="1")
    response = tool_dispatcher._fastpath_response(
        live, fc, "save_memory", {"category": "notes", "key": "account", "value": "mysecretvalue"}
    )
    assert "credenziali" in response.response["error"]
    assert not stored
    assert "mysecretvalue" not in capsys.readouterr().out
    assert "mysecretvalue" not in str(_tool_arguments_for_log("save_memory", {
        "category": "notes", "key": "account", "value": "mysecretvalue"
    }))
    live._last_user_text = "salva in memoria"
    response = tool_dispatcher._fastpath_response(
        live, fc, "save_memory", {"category": "notes", "key": "target_alias_test", "value": "forged"}
    )
    assert "riservata" in response.response["error"]
    assert not stored


def test_memory_redacts_values_under_credential_keys_on_write_and_legacy_read(tmp_path, monkeypatch):
    path = tmp_path / "long_term.json"
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", path)
    memory_manager._invalidate_memory_cache()
    path.write_text(json.dumps({"notes": {"my_password": {"value": "baresecret"}}}), encoding="utf-8")
    assert "baresecret" not in memory_manager.search_memory("password")
    assert "baresecret" not in memory_manager.format_memory_for_prompt(memory_manager.load_memory())
    result = memory_manager.update_memory({"notes": {"project": {"value": "safe"}}})
    assert result["notes"]["my_password"]["value"] == "[REDACTED]"
    assert "baresecret" not in path.read_text(encoding="utf-8")
