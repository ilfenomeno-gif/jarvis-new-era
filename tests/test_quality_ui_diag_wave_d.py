from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def test_hud_bridge_push_visemes_and_say_publishes_viseme_frames():
    from core.hud_bridge import HudBridge

    bridge = HudBridge()
    events: list[dict] = []
    bridge._broadcast = events.append

    frames = bridge.push_visemes("Ciao!")
    assert frames
    assert events[-1]["type"] == "visemes"
    assert all("viseme" in item and "duration" in item for item in events[-1]["frames"])

    events.clear()
    bridge.say("Bene", speak=True)
    if bridge._speak_timer:
        bridge._speak_timer.cancel()
    assert any(evt.get("type") == "visemes" for evt in events)


def test_hud_canvas_and_jarvis_ui_glance_wiring():
    import ui

    canvas = ui.HudCanvas.__new__(ui.HudCanvas)
    avatar = MagicMock()
    canvas._holo_avatar = avatar
    canvas.glance(0.4, -0.2, 1.5)
    avatar.glance.assert_called_once_with(0.4, -0.2, 1.5)

    canvas._holo_avatar = None
    canvas.glance(0.1, 0.2)

    proxy = ui.JarvisUI.__new__(ui.JarvisUI)
    proxy._win = SimpleNamespace(_glance_sig=MagicMock())
    proxy.glance(-0.5, 0.3, 0.8)
    proxy._win._glance_sig.emit.assert_called_once_with(-0.5, 0.3, 0.8)


def test_diagnostics_non_destructive_checks_read_only_and_secret_free(
    tmp_path, monkeypatch, capsys
):
    import diagnostics

    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    db_path = memory_dir / "test.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.close()

    assert "test.sqlite3:ok" in diagnostics.check_sqlite_health(tmp_path)

    port_status = diagnostics.check_local_ports((59991,))
    assert port_status == "59991:free"

    fake_resp = MagicMock(status_code=200, content=b'{"models":[{"name":"qwen"}]}')
    fake_resp.json.return_value = {"models": [{"name": "qwen"}]}
    monkeypatch.setattr(diagnostics.requests, "get", lambda *_a, **_k: fake_resp)
    assert "1 modelli" in diagnostics.check_ollama_local("http://127.0.0.1:11434")

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    vault = cfg_dir / "secrets.json"
    vault.write_text(json.dumps({"openai_api_key": "sk-topsecret-never-print"}), encoding="utf-8")
    monkeypatch.setattr(diagnostics, "SecretStore", lambda _p: SimpleNamespace(keys=lambda: ["openai_api_key"]))
    assert "1 chiavi" in diagnostics.check_secret_store(tmp_path)

    monkeypatch.setattr(diagnostics, "ROOT", tmp_path)
    rc = diagnostics.main(["--non-destructive"])
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[OK] SQLite Health" in captured
    assert "sk-topsecret-never-print" not in captured


def test_ci_workflows_and_requirements_alignment():
    root = Path(__file__).resolve().parents[1]
    quality = (root / ".github" / "workflows" / "quality-tests.yml").read_text(encoding="utf-8")
    sidecars = (root / ".github" / "workflows" / "build-sidecars.yml").read_text(encoding="utf-8")
    reqs = (root / "requirements.txt").read_text(encoding="utf-8")

    assert "B904" in quality and "SIM115" in quality
    assert "--ignore=tests/test_viewer3d.py" not in quality
    assert "pytest.ini" not in sidecars
    for pkg in ("pydantic", "python-dotenv", "openpyxl"):
        assert pkg in reqs
