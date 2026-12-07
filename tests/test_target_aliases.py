from pathlib import Path

import pytest

from actions import app_launcher
from actions.remember_target_alias import remember_target_alias
from core import target_aliases
from memory import memory_manager
from runtime.tool_dispatcher import _resolve_target_aliases


@pytest.fixture(autouse=True)
def isolated_memory(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    memory_manager._invalidate_memory_cache()


def test_app_alias_launches_verified_app_only_with_confirmation(tmp_path, monkeypatch):
    executable = tmp_path / "firefox.exe"
    executable.touch()
    monkeypatch.setattr(app_launcher, "find_executable", lambda name: executable if name == "Firefox" else None)
    monkeypatch.setattr(app_launcher, "_is_blocked", lambda _: False)
    monkeypatch.setattr(app_launcher, "_is_console_executable", lambda _: False)
    monkeypatch.setattr(app_launcher, "_wait_for_launched_app", lambda *_: None)
    monkeypatch.setattr(app_launcher, "_audit", lambda *_args, **_kwargs: None)
    launched = []
    monkeypatch.setattr(app_launcher.os, "startfile", launched.append)

    remember_target_alias(
        {"alias": "volpe", "kind": "app", "target": "Firefox"},
        user_text="Chiama Firefox volpe",
    )
    assert "confirmation" in app_launcher.launch_app("volpe").lower()
    assert not launched
    assert app_launcher.launch_app("volpe", confirmed=True).startswith("Launch requested")
    assert launched == [str(executable)]

    monkeypatch.setattr(app_launcher, "find_executable", lambda _: tmp_path / "different.exe")
    assert "no longer resolves" in app_launcher.launch_app("volpe", confirmed=True)
    assert launched == [str(executable)]


def test_file_and_site_aliases_resolve_only_when_requested(tmp_path):
    file = tmp_path / "progetto.txt"
    file.write_text("test", encoding="utf-8")
    target_aliases.remember_alias("appunti progetto", "file", str(file), f"associa appunti progetto a {file}")
    target_aliases.remember_alias(
        "mio sito", "site", "https://example.com/guide",
        "associa mio sito a https://example.com/guide",
    )
    args = _resolve_target_aliases("file_processor", {"file_path": "appunti progetto"}, "apri appunti progetto")
    assert Path(args["file_path"]) == file
    args = _resolve_target_aliases("open_website", {"url": "mio sito"}, "apri mio sito")
    assert args["url"] == "https://example.com/guide"
    assert "https://example.com/guide" in memory_manager.contextual_memory_for_prompt("apri mio sito")
    with pytest.raises(ValueError, match="non è stato richiesto"):
        _resolve_target_aliases("open_website", {"url": "mio sito"}, "apri altro")
    file.unlink()
    with pytest.raises(ValueError, match="non esiste"):
        _resolve_target_aliases("file_processor", {"file_path": "appunti progetto"}, "apri appunti progetto")


def test_game_alias_uses_verified_installed_game(tmp_path, monkeypatch):
    from actions import game_launcher

    root = tmp_path / "steam-game"
    root.mkdir()
    game = {"name": "Victoria 3", "store": "steam", "appid": "529340", "root": root, "exe": None}
    monkeypatch.setattr(game_launcher, "list_games", lambda: [game])
    monkeypatch.setattr(game_launcher, "_pick_exe_deep", lambda *_: None)
    launched = []
    monkeypatch.setattr(game_launcher, "_start", lambda selected, exe: launched.append(selected) or "started")
    target_aliases.remember_alias("vicky", "game", "Victoria 3", "chiama Victoria 3 vicky")
    assert game_launcher.game_launcher({"name": "vicky"}) == "started"
    assert launched == [game]
    game["appid"] = "123"
    assert "no longer resolves" in game_launcher.game_launcher({"name": "vicky"})
    assert len(launched) == 1


def test_associations_require_user_evidence_and_reject_secrets(tmp_path):
    file = tmp_path / "file.txt"
    file.touch()
    with pytest.raises(ValueError, match="esplicitamente"):
        target_aliases.remember_alias("lavoro", "file", str(file), "apri il file")
    with pytest.raises(ValueError, match="esplicitamente"):
        target_aliases.remember_alias("lavoro", "file", str(file), f"non associare lavoro a {file}")
    with pytest.raises(ValueError, match="query"):
        target_aliases.remember_alias(
            "portale", "site", "https://example.com/?session=123",
            "chiama portale https://example.com/?session=123",
        )
    assert not memory_manager.load_memory()["notes"]


def test_alias_action_receives_actual_user_text_via_registry(tmp_path, monkeypatch):
    from core.action_loader import discover_actions

    monkeypatch.setenv("JARVIS_AGENT_OS", "0")
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    file = tmp_path / "report.txt"
    file.touch()
    registry = discover_actions(Path(__file__).resolve().parents[1] / "actions", logger=lambda _: None)
    result = registry.run(
        "remember_target_alias",
        {"alias": "report lavoro", "kind": "file", "target": str(file)},
        ctx={"user_text": f"associa report lavoro al file {file}"},
    )
    assert result.startswith("Associazione salvata")
    assert target_aliases.lookup_alias("report lavoro", "file")["target"] == str(file)


def test_local_router_exposes_alias_actions_and_resource_tool(tmp_path):
    from core.tool_router import ToolRouter
    from main import JarvisLive

    file = tmp_path / "report.txt"
    file.touch()
    target_aliases.remember_alias("bozza", "file", str(file), f"associa bozza a {file}")
    live = JarvisLive.__new__(JarvisLive)
    live._tool_router = ToolRouter()
    live._all_tool_declarations = lambda: [
        {"name": name} for name in (
            "remember_target_alias", "propose_rule_update", "file_processor",
            "app_launcher", "save_memory",
        )
    ]
    assert "file_processor" in {item["name"] for item in live._select_local_tool_declarations("apri bozza")}
    assert "remember_target_alias" in {
        item["name"] for item in live._select_local_tool_declarations(f"associa bozza a {file}")
    }
    assert "propose_rule_update" in {
        item["name"] for item in live._select_local_tool_declarations("aggiungi la regola di sintesi")
    }
