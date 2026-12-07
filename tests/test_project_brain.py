"""Tests for Project Brain (Hybrid Auto+Pin), 3-Tier Workspace Trust, and HUD pill."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from core.memory_store import MemoryStore
from core.project_brain import ProjectBrain, reset_project_brain
from core.undo import undo_last
from core.workspace_trust import classify_workspace_action, snapshot_file_for_undo


def test_project_brain_hybrid_auto_and_pin_persists_and_ignores_browser(tmp_path) -> None:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    store = MemoryStore(tmp_path / "pb.sqlite3")
    try:
        brain = ProjectBrain(store=store, ttl_seconds=10.0)
        snap = brain.pin(repo)
        assert snap.pinned is True
        assert snap.source == "pinned"
        assert snap.name == "demo_repo"

        # Browser foreground window must NEVER override a pinned workspace
        resolved, src = brain.resolve_active_workspace(
            window_title="Google Chrome - Docs", process_name="chrome.exe"
        )
        assert resolved == repo.resolve()
        assert src == "pinned"

        # Persisted across restart
        reloaded = ProjectBrain(store=store, ttl_seconds=10.0)
        assert reloaded.pinned_root == repo.resolve()

        # Unpin restores auto-detect mode (can match recent repo in VS Code title)
        reloaded.unpin()
        assert reloaded.pinned_root is None
        auto_root, auto_src = reloaded.resolve_active_workspace(
            window_title="main.py - demo_repo - Visual Studio Code",
            process_name="code.exe",
        )
        assert auto_root == repo.resolve()
        assert auto_src == "auto"
    finally:
        store.close()


def test_project_brain_git_snapshot_and_secret_redaction(tmp_path) -> None:
    repo = tmp_path / "git_proj"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True, capture_output=True)
    tracked = repo / "app.py"
    tracked.write_text("print('v1')\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    tracked.write_text("print('v2')\n", encoding="utf-8")

    store = MemoryStore(tmp_path / "pb_git.sqlite3")
    try:
        brain = ProjectBrain(store=store)
        brain.pin(repo)
        brain.record_error("Auth failed with token sk-proj-supersecret1234567890abcdef")
        snap = brain.get_snapshot(force_refresh=True, probe_ports=False)
        assert snap is not None
        assert snap.git_branch
        assert snap.git_dirty_count == 1
        assert "app.py" in snap.changed_files
        assert snap.recent_errors
        assert "supersecret1234567890abcdef" not in snap.recent_errors[0]

        prompt_txt = brain.format_prompt_context()
        assert "Progetto attivo [PIN]" in prompt_txt
        assert "supersecret1234567890abcdef" not in prompt_txt
    finally:
        store.close()


def test_workspace_trust_three_tiers_and_undo_snapshot(tmp_path) -> None:
    pinned = tmp_path / "pinned"
    pinned.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    # Tier 1: silent read-only & pinned test command
    assert classify_workspace_action("workspace_reader", {"path": str(pinned / "a.py")}, pinned).tier == 1
    assert classify_workspace_action("terminal_run", {"command": "pytest -q", "cwd": str(pinned)}, pinned).tier == 1
    assert classify_workspace_action("project_brain", {"mode": "status"}, pinned).tier == 1

    # Tier 2: writes strictly inside pinned workspace
    t2 = classify_workspace_action("terminal_assistant", {"action": "create_python", "path": str(pinned / "mod.py")}, pinned)
    assert t2.tier == 2 and t2.mode == "preview_undo"

    # Tier 3: outside pinned workspace, destructive, or sensitive paths
    assert classify_workspace_action("terminal_assistant", {"action": "create_python", "path": str(outside / "x.py")}, pinned).tier == 3
    assert classify_workspace_action("terminal_assistant", {"action": "create_python", "path": str(pinned / ".env")}, pinned).tier == 3
    assert classify_workspace_action("kill_process", {"reference": "p1"}, pinned).tier == 3

    # 1-click Undo snapshot restores modified file & removes newly created file
    existing = pinned / "edit_me.txt"
    existing.write_text("before", encoding="utf-8")
    assert snapshot_file_for_undo(existing, "edit_me")
    existing.write_text("after", encoding="utf-8")
    assert "Ripristinato edit_me.txt" in undo_last()
    assert existing.read_text(encoding="utf-8") == "before"

    created = pinned / "new_file.txt"
    assert snapshot_file_for_undo(created, "new_file")
    created.write_text("brand new", encoding="utf-8")
    assert "Rimosso file creato new_file.txt" in undo_last()
    assert not created.exists()


def test_project_brain_action_modes_and_hud_pill(tmp_path, monkeypatch) -> None:
    from PyQt6.QtWidgets import QApplication

    from actions.project_brain import project_brain
    from ui_components.mark58_deck import Mark58HeaderBar

    repo = tmp_path / "hud_repo"
    repo.mkdir()
    (repo / "package.json").write_text("{}", encoding="utf-8")

    reset_project_brain()
    store = MemoryStore(tmp_path / "action_pb.sqlite3")
    monkeypatch.setattr("core.project_brain._brain", ProjectBrain(store=store))

    app = QApplication.instance() or QApplication([])
    header = Mark58HeaderBar("JARVIS")
    player = SimpleNamespace(set_project_context=header.set_project_context)

    try:
        res_pin = json.loads(project_brain({"mode": "pin", "path": str(repo)}, player=player))
        assert res_pin["ok"] is True
        assert "PIN: hud_repo" in header._project_pill_text

        res_recent = json.loads(project_brain({"mode": "list_recent"}, player=player))
        assert str(repo.resolve()) in res_recent["recent"]

        res_unpin = json.loads(project_brain({"mode": "unpin"}, player=player))
        assert res_unpin["ok"] is True
        assert header._project_pill_text == "AUTO: NO PROJECT"
    finally:
        header.stop_timers()
        header.close()
        header.deleteLater()
        app.processEvents()
        store.close()
        reset_project_brain()
