import json
import os

from actions import game_launcher as gl


def _fake_steam(tmp_path, monkeypatch):
    steam = tmp_path / "Steam"
    lib = steam / "steamapps"
    game = lib / "common" / "Crusader Kings III" / "binaries"
    game.mkdir(parents=True)
    (game / "ck3.exe").write_bytes(b"MZ" + b"0" * 50)
    (game / "unins000.exe").write_bytes(b"MZ" + b"0" * 500)
    (lib / "appmanifest_1158310.acf").write_text(
        '"AppState"\n{\n"appid" "1158310"\n"name" "Crusader Kings III"\n"installdir" "Crusader Kings III"\n}',
        encoding="utf-8",
    )
    monkeypatch.setattr(gl, "_steam_root", lambda: steam)
    monkeypatch.setattr(gl, "_epic_games", lambda: [])
    return game / "ck3.exe"


def test_list_and_picks_main_exe(tmp_path, monkeypatch):
    exe = _fake_steam(tmp_path, monkeypatch)
    games = gl.list_games()
    assert games[0]["appid"] == "1158310" and games[0]["exe"] == exe
    assert "Crusader Kings III" in gl.game_launcher({"action": "list"})
    assert json.loads(gl.game_launcher({"action": "list"}))[0]["store"] == "steam"


def test_launch_by_name_uses_steam_uri(tmp_path, monkeypatch):
    _fake_steam(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(os, "startfile", lambda uri: started.append(uri), raising=False)
    assert "Steam" in gl.game_launcher({"name": "crusader kings 3".replace("3", "III")})
    assert started == ["steam://rungameid/1158310"]


def test_exe_path_must_be_inside_library_and_not_installer(tmp_path, monkeypatch):
    exe = _fake_steam(tmp_path, monkeypatch)
    outside = tmp_path / "evil.exe"
    outside.write_bytes(b"MZ")
    assert "not inside" in gl.game_launcher({"exe_path": str(outside)})
    assert "blocked" in gl.game_launcher({"exe_path": str(exe.with_name("unins000.exe"))})
    monkeypatch.setattr(os, "startfile", lambda uri: None, raising=False)
    assert "Steam" in gl.game_launcher({"exe_path": str(exe)})


def test_launch_by_name_direct_runs_exe_and_find_lists_it(tmp_path, monkeypatch):
    exe = _fake_steam(tmp_path, monkeypatch)
    ran = []

    class _Proc:
        pid = 1

    monkeypatch.setattr(gl.subprocess, "Popen", lambda cmd, **kw: ran.append(cmd) or _Proc())
    assert "Launched ck3.exe" in gl.game_launcher({"name": "Crusader Kings III", "direct": True})
    assert ran == [[str(exe)]]
    found = json.loads(gl.game_launcher({"action": "find", "name": "crusader"}))
    assert found["best_exe"] == str(exe) and all("unins" not in c for c in found["candidates"])


def test_router_exposes_game_launcher_for_launch_verbs():
    from core.tool_router import ToolRouter

    router = ToolRouter()
    for text in ('avvia victoria 3 da .exe', 'avvia victoria 3'):
        names = {n for g in router._matched_groups(text) for n in g.tools}
        assert 'game_launcher' in names

