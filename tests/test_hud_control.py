"""Tests for hud_control (Jarvis drives the HUD 3D map) and the HudBridge
command channel. No real HUD/browser needed."""
from __future__ import annotations

import json

from actions import hud_control as hc
from core.hud_bridge import HudBridge


class _Player:
    def __init__(self):
        self.commands = []

    def hud_command(self, action, **kw):
        self.commands.append((action, kw))


def test_unknown_action_fails():
    line = hc.hud_control({"action": "nope"}, player=_Player())
    assert line.startswith("status=failed")


def test_no_player_fails():
    line = hc.hud_control({"action": "tour"}, player=None)
    assert "not available" in line


def test_open_system_validates_and_sends():
    p = _Player()
    line = hc.hud_control({"action": "open_system", "system": "gev"}, player=p)
    assert line.startswith("status=done")
    assert p.commands == [("open_system", {"id": "gev"})]
    # unknown system
    line = hc.hud_control({"action": "open_system", "system": "nope"}, player=_Player())
    assert line.startswith("status=failed")


def test_tour_and_run():
    p = _Player()
    assert hc.hud_control({"action": "tour"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("tour", {})
    p2 = _Player()
    line = hc.hud_control({"action": "run", "scenario": "Apri Netflix"}, player=p2)
    assert line.startswith("status=done")
    assert p2.commands[-1] == ("run", {"scenario": "Apri Netflix"})
    # unknown scenario
    assert hc.hud_control({"action": "run", "scenario": "x"}, player=_Player()).startswith("status=failed")


def test_say_and_set_task():
    p = _Player()
    assert hc.hud_control({"action": "say", "text": "ciao"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("say", {"text": "ciao"})
    assert hc.hud_control({"action": "say", "text": "  "}, player=_Player()).startswith("status=failed")
    p2 = _Player()
    assert hc.hud_control({"action": "set_task", "progress": 50, "status": "running"}, player=p2).startswith("status=done")
    assert p2.commands[-1] == ("set_task", {"progress": 50, "status": "running"})


def test_tool_contract():
    assert hc.TOOL["risk_class"] == "read"
    assert hc.TOOL["name"] == "hud_control"
    assert "action" in hc.TOOL["parameters"]["properties"]


# ── HudBridge.command channel ────────────────────────────────────────────────
def test_bridge_command_broadcasts():
    hud = HudBridge()
    received = []
    import queue as _q
    q = _q.Queue()
    with hud._lock:
        hud._clients.add(q)
    hud.command("open_system", id="gev")
    msg = json.loads(q.get(timeout=2))
    assert msg["type"] == "command"
    assert msg["action"] == "open_system"
    assert msg["id"] == "gev"


def test_hud_html_handles_command():
    from pathlib import Path
    html = (Path("core") / "jarvis_hud.html").read_text(encoding="utf-8")
    assert 'case"command":handleCommand(m)' in html
    assert "function handleCommand" in html
    assert 'openSystem(m.id)' in html
    assert "run(m.scenario)" in html


def test_robotic_ring_actions_validation_and_dispatch():
    p = _Player()
    assert hc.hud_control(
        {"action": "open_ring", "ring": "dati", "section": "moduli", "sub_index": 2},
        player=p,
    ).startswith("status=done")
    assert p.commands[-1] == (
        "open_ring",
        {"ring": "dati", "section": "moduli", "sub_index": 2},
    )
    assert hc.hud_control({"action": "open_ring", "ring": "azioni"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("open_ring", {"ring": "azioni"})
    assert hc.hud_control({"action": "open_ring", "ring": "quick"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("open_ring", {"ring": "azioni"})
    assert hc.hud_control({"action": "open_ring", "ring": "bad"}, player=p).startswith("status=failed")

    assert hc.hud_control({"action": "close_ring"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("close_ring", {})

    assert hc.hud_control({"action": "zoom", "level": 1.6}, player=p).startswith("status=done")
    assert p.commands[-1] == ("zoom", {"level": 1.6})
    assert hc.hud_control({"action": "zoom", "reset": True}, player=p).startswith("status=done")
    assert p.commands[-1] == ("zoom", {"reset": True})
    assert hc.hud_control({"action": "zoom"}, player=p).startswith("status=failed")

    assert hc.hud_control({"action": "open_panel", "panel": "sistema"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("open_panel", {"panel": "sistema"})
    assert hc.hud_control({"action": "open_panel", "panel": "invalid"}, player=p).startswith("status=failed")

    assert hc.hud_control({"action": "toggle_2d_safe", "on": True}, player=p).startswith("status=done")
    assert p.commands[-1] == ("toggle_2d_safe", {"on": True})

    assert hc.hud_control({"action": "ring_action", "target": "whiteboard"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("ring_action", {"target": "whiteboard"})
    assert hc.hud_control({"action": "ring_action", "target": "unknown"}, player=p).startswith("status=failed")


def test_status_lists_ring_capabilities_without_ui():
    line = hc.hud_control({"action": "status"}, player=None)
    assert line.startswith("status=done")
    assert "sistema" in line and "toggle_2d_safe" in line


def test_turn_correlator_discards_timed_out_task():
    import main

    tracker = main._LiveTurnCorrelator()
    session = object()
    tracker.register(session, "expired")
    tracker.register(session, "fresh")
    assert tracker.current(session)[1] == "expired"
    tracker.discard_task("expired")
    assert tracker.current(session)[1] == "fresh"
    tracker.discard_task(None)
    assert tracker.current(session)[1] == "fresh"


def test_iris_reveal_routing_native_hud_and_gev_ui_retry(monkeypatch):
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QApplication

    import ui
    from core.tool_router import ToolRouter
    from ui_components.native_hud import NativeJarvisHud

    decls = [
        {"name": "hud_control", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}},
        {"name": "app_launcher", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}},
    ]
    for phrase in ("apri iris", "mostra iris"):
        selected = {d["name"] for d in ToolRouter().select_for_request(phrase, decls)}
        assert "hud_control" in selected
        assert "app_launcher" not in selected

    app = QApplication.instance() or QApplication([])
    hud = NativeJarvisHud(use_html_center=False)
    try:
        hud.set_hud_visible(False)
        assert hud._chat_panel.isHidden()
        assert hud.handle_command("reveal", on=True) is True
        assert not hud._chat_panel.isHidden()
        assert not hud._cockpit_left.isHidden()
        assert not hud._cockpit_right.isHidden()
        assert hud._header_frame.isHidden()
        assert hud._bar_frame.isHidden()
        assert "Iris" in hud._log_label.text()
    finally:
        hud.stop_timers()
        hud.close()
        app.processEvents()

    # JarvisUI.handle_native_hud_command forwards "reveal" and MainWindow switches back to active HUD
    emitted = []
    ui_stub = SimpleNamespace(_win=SimpleNamespace(_native_hud_cmd_sig=SimpleNamespace(emit=emitted.append)))
    assert ui.JarvisUI.handle_native_hud_command(ui_stub, "reveal", on=True) is True
    assert emitted == [{"action": "reveal", "on": True}]

    stack_calls = []
    active_hud = object()
    win_reveal = SimpleNamespace(
        _gev_tab_open=False,
        _active_hud_widget=lambda: active_hud,
        _hud_cam_stack=SimpleNamespace(setCurrentWidget=lambda w: stack_calls.append(("hud", w))),
        _main_content_stack=SimpleNamespace(setCurrentWidget=lambda w: stack_calls.append(("main", w))),
        _browser_split="browser_split",
        _native_hud=SimpleNamespace(handle_command=lambda action, **kw: stack_calls.append(("native", action, kw))),
    )
    ui.MainWindow._on_native_hud_command(win_reveal, {"action": "reveal", "on": True})
    assert stack_calls == [
        ("hud", active_hud),
        ("main", "browser_split"),
        ("native", "reveal", {"on": True}),
    ]

    # MainWindow._system_action("gev") calls load_gev and show_gev_tab
    calls = []
    win_stub = SimpleNamespace(
        load_gev=lambda: calls.append("load_gev"),
        show_gev_tab=lambda: calls.append("show_gev_tab"),
    )
    ui.MainWindow._system_action(win_stub, "gev")
    assert calls == ["load_gev", "show_gev_tab"]

    # Bounded QTimer auto-retry on GEV load when Vite is still booting
    monkeypatch.setattr(ui, "_gev_port_ready", lambda: False)
    started = []
    fake_timer = SimpleNamespace(start=lambda: started.append("start"), stop=lambda: started.append("stop"))
    gev_win = SimpleNamespace(
        _gev_load_started=False,
        _gev_ready_evt=SimpleNamespace(is_set=lambda: False, clear=lambda: None),
        _gev_retry_count=0,
        _gev_max_retries=15,
        _gev_retry_timer=fake_timer,
        _gev_placeholder_label=SimpleNamespace(setText=lambda _t: None),
        _log_sig=SimpleNamespace(emit=lambda m: started.append(("log", m))),
    )
    ui.MainWindow._on_gev_load_finished(gev_win, False)
    assert started == ["start"]
    gev_win._gev_retry_count = 15
    ui.MainWindow._on_gev_load_finished(gev_win, False)
    assert any(isinstance(item, tuple) and item[0] == "log" for item in started)

