from __future__ import annotations

from pathlib import Path

import main

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "prompts" / "system_lean.txt"


def test_lean_system_prompt_is_opt_in_and_small(monkeypatch):
    monkeypatch.delenv("JARVIS_LEAN_SYSTEM", raising=False)
    full = main._load_system_prompt()
    monkeypatch.setenv("JARVIS_LEAN_SYSTEM", "1")
    lean = main._load_session_system_prompt()

    assert lean != full
    assert len(lean.encode("utf-8")) < 4096
    assert len(lean) < len(full) / 8
    assert "SECURITY POLICY (MANDATORY)" in lean
    assert "UNTRUSTED" in lean
    assert "CONFIRMATION_PENDING" in lean


def test_lean_prompt_only_references_declared_tools():
    from core import tool_slim
    from core.task_orchestrator import TASK_TOOL_DECLARATIONS

    text = LEAN.read_text(encoding="utf-8")
    allowed = tool_slim.KEEP_TOOLS | {t["name"] for t in TASK_TOOL_DECLARATIONS}
    for tool in (
        "open_app", "computer_settings", "capture_and_analyze_screen", "youtube_video",
        "delegate_task", "cua_driver", "web_search", "undo",
    ):
        assert tool in text and tool in allowed
    for removed in ("game_launcher", "app_launcher", "viewer_3d", "hud_control", "terminal_assistant"):
        assert removed not in text
