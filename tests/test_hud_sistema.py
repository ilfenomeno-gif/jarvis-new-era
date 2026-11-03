"""Tests for the HUD SISTEMA tab and the /api/system endpoint (Jarvis VII)."""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from pathlib import Path

from core.hud_bridge import HudBridge


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_hud_html_has_sistema_tab():
    html = (Path("core") / "jarvis_hud.html").read_text(encoding="utf-8")
    assert 'data-t="sistema"' in html
    assert 'id="sistema"' in html
    assert '"/api/system"' in html
    assert "crea un collegamento .lnk" in html
    assert "sysAction" in html
    # the requested entries
    for action in ("fullscreen", "desktop_shortcut", "autostart", "remote",
                   "dictation", "customize", "audio", "memory", "plugins"):
        assert f'data-a="{action}"' in html, action
    # tab switcher includes sistema
    assert '["chat","dati","sistema"]' in html


def test_bridge_system_endpoint_fires_callback():
    hud = HudBridge(port=_free_port())
    url = hud.start(window="none")
    received = []
    received_event = threading.Event()
    hud.on_system = lambda a: (received.append(a), received_event.set())
    body = json.dumps({"action": "fullscreen"}).encode()
    req = urllib.request.Request(url + "/api/system?token=" + hud._access_token, data=body,
                                 headers={"Content-Type": "application/json", "X-HUD": "1"},
                                 method="POST")
    r = urllib.request.urlopen(req, timeout=5)
    assert received_event.wait(2)
    hud.stop()
    assert r.status == 204
    assert received == ["fullscreen"]


def test_bridge_system_endpoint_rejects_bad_body():
    hud = HudBridge(port=_free_port())
    url = hud.start(window="none")
    time.sleep(0.5)
    body = json.dumps({"nope": 1}).encode()
    req = urllib.request.Request(url + "/api/system?token=" + hud._access_token, data=body,
                                 headers={"Content-Type": "application/json", "X-HUD": "1"},
                                 method="POST")
    try:
        urllib.request.urlopen(req, timeout=5)
        code = 200
    except urllib.error.HTTPError as e:
        code = e.code
    hud.stop()
    assert code == 400


def test_mainwindow_system_action_dispatch():
    """_system_action routes known actions and logs unknown ones (no Qt needed)."""
    import ui as ui_module
    calls = []
    logs = []

    class FakeWin:
        def _toggle_fullscreen(self): calls.append("fullscreen")
        def _create_desktop_shortcut(self): calls.append("desktop_shortcut")
        def _toggle_autostart(self): calls.append("autostart")
        def _open_remote(self): calls.append("remote")
        def _open_customize(self): calls.append("customize")
        def _open_audio_devices(self): calls.append("audio")
        def _open_memory_panel(self): calls.append("memory")
        def _open_plugin_manager(self): calls.append("plugins")
        def _toggle_dictation(self, enabled): calls.append(("dictation", enabled))

        class _log_sig:
            @staticmethod
            def emit(msg):
                logs.append(msg)

    win = FakeWin()
    for a in ("fullscreen", "desktop_shortcut", "autostart", "remote",
              "customize", "audio", "memory", "plugins"):
        ui_module.MainWindow._system_action(win, a)
    assert calls[:8] == ["fullscreen", "desktop_shortcut", "autostart", "remote",
                         "customize", "audio", "memory", "plugins"]
    ui_module.MainWindow._system_action(win, "dictation")
    assert ("dictation", True) in calls
    ui_module.MainWindow._system_action(win, "dictation_stop")
    assert ("dictation", False) in calls
    ui_module.MainWindow._system_action(win, "nope")
    assert any("unknown system action" in m for m in logs)


def test_jarvis_ui_hud_command_is_delegated_to_main_window():
    from types import SimpleNamespace
    from ui import JarvisUI

    ui = object.__new__(JarvisUI)
    ui._win = SimpleNamespace()
    command = lambda *_args, **_kwargs: None

    ui.hud_command = command

    assert ui._win.hud_command is command


def test_dictation_toggle_updates_hud_state_and_native_button():
    import ui as ui_module

    commands = []

    class Button:
        def __init__(self):
            self.checked = False
            self.text = ""

        def blockSignals(self, _blocked):
            pass

        def setChecked(self, value):
            self.checked = value

        def setText(self, value):
            self.text = value

    button = Button()
    win = type("FakeWin", (), {})()
    win.on_dictation_toggle = lambda _enabled: True
    win._dictation_btn = button
    win._log_sig = type("Log", (), {"emit": staticmethod(lambda _message: None)})()
    win.hud_command = lambda action, **kwargs: commands.append((action, kwargs))
    win._send_hud_command = lambda action, **kwargs: win.hud_command(action, **kwargs)

    ui_module.MainWindow._toggle_dictation(win, True)

    assert button.checked is True
    assert button.text.startswith("■")
    assert commands == [
        (
            "dictation_state",
            {
                "active": True,
                "message": "Dettatura offline avviata. Premi di nuovo il microfono per fermare.",
            },
        )
    ]


def test_dictation_start_failure_is_reported_in_hud():
    import ui as ui_module

    commands = []

    class Button:
        def blockSignals(self, _blocked):
            pass

        def setChecked(self, _checked):
            pass

    win = type("FakeWin", (), {})()
    win.on_dictation_toggle = lambda _enabled: False
    win._dictation_btn = Button()
    win._log_sig = type("Log", (), {"emit": staticmethod(lambda _message: None)})()
    win._send_hud_command = lambda action, **kwargs: commands.append((action, kwargs))

    ui_module.MainWindow._toggle_dictation(win, True)

    assert commands == [
        (
            "dictation_state",
            {
                "active": False,
                "message": (
                    "Dettatura non avviata: controlla il log, il microfono "
                    "e la disponibilità del modello Whisper locale."
                ),
            },
        )
    ]
