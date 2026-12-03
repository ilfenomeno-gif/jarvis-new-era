from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_obedience_with_community_and_eu_law_boundary_across_prompts():
    policy = (ROOT / "regole e vincoli" / "regole e vincoli.md").read_text(encoding="utf-8")
    prompt = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
    soul = (ROOT / "soul.md").read_text(encoding="utf-8")
    gemini_chat = (ROOT / "core" / "gemini_chat.py").read_text(encoding="utf-8")

    assert "dannosa per la comunità" in policy
    assert "leggi dell'Unione Europea" in policy

    assert "harmful to the community" in prompt
    assert "European Union laws" in prompt

    assert "dannosa per la comunità" in soul
    assert "leggi dell'Unione Europea" in soul

    assert "harm the community" in gemini_chat
    assert "European Union laws" in gemini_chat
