from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from core.study_maps import generate_study_map
from ui_components.hud_host import use_html_hud, use_hybrid_html_center
from ui_components.hybrid_center import build_hybrid_center_html, parse_hybrid_console_message
from ui_components.native_hud import _format_chat_html_text
from ui_components.native_hud_data import (
    DATA_SECTIONS,
    DEPENDENCIES_MAP,
    MODULES,
    MODULES_BY_ID,
    SCENARIOS,
    SYSTEM_ACTIONS,
)

pytestmark = pytest.mark.isolated


def test_native_chat_formats_only_safe_web_links():
    formatted = _format_chat_html_text(
        '[Docs](https://docs.python.org/3/) https://example.com. '
        '[bad](javascript:alert(1)) https://user:pass@example.com'
    )
    assert '<a href="https://docs.python.org/3/">Docs</a>' in formatted
    assert '<a href="https://example.com/">https://example.com</a>.' in formatted
    assert formatted.count("<a ") == 2
    assert "javascript:alert" in formatted


def test_use_html_hud_defaults_to_native_and_honors_flag(monkeypatch):
    monkeypatch.delenv("JARVIS_HTML_HUD", raising=False)
    assert use_html_hud() is False

    monkeypatch.setenv("JARVIS_HTML_HUD", "1")
    assert use_html_hud() is True

    monkeypatch.setenv("JARVIS_HTML_HUD", "0")
    assert use_html_hud() is False


def test_active_hud_widget_prefers_native_hud_unless_html_enabled(monkeypatch):
    import ui as ui_module

    hud = object()
    native_hud = object()
    browser = object()
    window = SimpleNamespace(
        hud=hud,
        _native_hud=native_hud,
        _hud_browser_view=browser,
        _hud_browser_requested=False,
        _hud_browser_loaded=False,
    )

    monkeypatch.delenv("JARVIS_HTML_HUD", raising=False)
    assert ui_module.MainWindow._active_hud_widget(window) is native_hud

    monkeypatch.setenv("JARVIS_HTML_HUD", "1")
    assert ui_module.MainWindow._active_hud_widget(window) is browser

    monkeypatch.setenv("JARVIS_HTML_HUD", "0")
    window._hud_browser_requested = True
    assert ui_module.MainWindow._active_hud_widget(window) is browser


def test_native_study_whiteboard_renders_zooms_and_exports(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from ui_components.native_whiteboard import NativeStudyWhiteboard

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    closed = []
    board = NativeStudyWhiteboard(on_close=lambda: closed.append(True))
    generated = generate_study_map(
        "mind_map",
        "Test Mappa Nativa",
        {"branches": [{"label": "PyQt6", "children": ["QGraphicsView", "QSvgRenderer"]}]},
    )

    assert board.load_svg(
        title=generated["title"],
        map_type=generated["map_type"],
        label=generated["label"],
        svg_xml=generated["svg"],
    )
    assert board.zoom_in() > 1.0
    assert board.zoom_out() >= 0.35
    board.reset_zoom()

    svg_file = board.export_svg(tmp_path)
    png_file = board.export_png(tmp_path)
    assert svg_file.exists() and "<svg" in svg_file.read_text(encoding="utf-8")
    assert png_file.read_bytes().startswith(b"\x89PNG")

    board.close_board()
    assert closed == [True]
    board.close()


def test_native_jarvis_hud_full_parity(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from ui_components.native_hud import GAUGE_KEYS, NativeJarvisHud

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    sent_texts: list[str] = []
    sys_actions: list[str] = []
    hud = NativeJarvisHud(
        on_send_text=sent_texts.append,
        on_system_action=sys_actions.append,
    )

    try:
        assert hud._module_list.count() == len(MODULES)
        assert set(hud._gauges) == set(GAUGE_KEYS)
        assert hud.tabs.count() == 4
        assert [hud.tabs.tabText(i) for i in range(4)] == [
            "CHAT",
            "DATI",
            "SISTEMA",
            "PLUGINS & CONNECTIONS",
        ]
        assert len(SYSTEM_ACTIONS) == 9
        assert len(SCENARIOS) == 6

        hud._chat_input.setText("Ciao Jarvis")
        hud._chat_send.click()
        assert sent_texts == ["Ciao Jarvis"]

        assert hud.handle_command("open_system", id="gev") is True
        assert hud.orbital.view_id == "gev"
        assert hud.handle_command("top_view", on=True) is True
        assert hud.orbital.top_view is True
        assert hud.handle_command("set_task", progress=70, status="running") is True
        assert "70%" in hud._task_label.text()

        hud.update_stats(
            {"cpu": 42, "ram": 58, "net": 2048, "gpu": 15, "temperature": 61, "uptime": 3600, "processes": 120, "os": "Win11"},
            symbiosis={"status": "ok"},
        )
        assert hud._gauges["CPU"]._text == "42%"
        assert hud._gauges["TMP"]._text == "61°"
        assert "status" in hud._symbiosis_label.toPlainText()

        hud.set_audio_level(0.8)
        hud._low_cpu_btn.click()
        assert hud.orbital.low_cpu is True

        exported = hud.export_data_json(tmp_path)
        assert exported.exists()

        hud._dispatch_system_action("fullscreen")
        assert sys_actions == ["fullscreen"]
    finally:
        hud.stop_timers()
        hud.close()


def test_main_ui_starts_in_native_hud_by_default(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.delenv("JARVIS_HTML_HUD", raising=False)
    from PyQt6.QtWidgets import QApplication

    import ui as ui_module

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    jarvis = ui_module.JarvisUI("")
    win = jarvis._win
    assert win._hud_cam_stack.currentWidget() is win._native_hud
    assert jarvis.handle_native_hud_command(
        "study_board_show",
        title="X",
        svg="<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'/>",
    ) is True
    assert jarvis.handle_native_hud_command("open_system", id="core") is True
    assert jarvis.handle_native_hud_command("unknown_action") is False
    app.processEvents()
    win._layout_timer.stop()
    win.close()


def test_use_hybrid_html_center_flag_and_offscreen_default():
    assert use_hybrid_html_center({}) is True
    assert use_hybrid_html_center({"JARVIS_HYBRID_CENTER": "0"}) is False
    assert use_hybrid_html_center({"JARVIS_HYBRID_CENTER": "false"}) is False
    assert use_hybrid_html_center({"QT_QPA_PLATFORM": "offscreen"}) is False
    assert (
        use_hybrid_html_center(
            {"QT_QPA_PLATFORM": "offscreen", "JARVIS_HYBRID_CENTER": "1"}
        )
        is True
    )


def test_hybrid_center_html_offline_and_valid_js(tmp_path):
    html = build_hybrid_center_html(MODULES, DEPENDENCIES_MAP, DATA_SECTIONS)
    assert "https://" not in html
    assert "http://" not in html
    assert "window.jarvisStage" in html
    assert "#000000" in html
    for token in (
        "JARVIS",
        "DATI",
        "SISTEMA",
        "PLUGINS",
        "AZIONI RAPIDE",
        "INDIETRO",
        "STATE_THEMES",
        "#00d4ff",
        "#f5b041",
        "#ff3355",
        "#34d399",
        "cardHitBoxes",
        "CPU",
        "MEM",
        "NET",
        "GPU",
        "TMP",
        "UP",
        "PROC",
        "OS",
        "REMOTE CONTROL",
        "FULLSCREEN",
        "CREATE DESKTOP SHORTCUT",
        "AUTO-START: OFF",
        "CUSTOMISE ASSISTANT",
        "AUDIO DEVICES",
        "MEMORY",
        "OFFLINE DICTATION",
        "GOD'S EYE VIEW",
        "LAVAGNA",
        "zoomInBtn",
        "openArc",
        "activeSecIdx",
        "setPlugins",
        "ESPORTA JSON",
        "autoFit",
        "setTransform",
        "ResizeObserver",
        "openRing",
        "drawNeuralNetwork",
        "rgba(143, 252, 255, 0.75)",
    ):
        assert token in html
    assert "drawNeuralNetwork(w, h);" in html
    assert "2D SAFE (J.A.R.V.I.S)" not in html
    for mod in MODULES:
        assert mod["id"] in html

    assert parse_hybrid_console_message("plain log") is None
    assert parse_hybrid_console_message("HYBRID_MSG:{broken") is None
    assert parse_hybrid_console_message('HYBRID_MSG:{"type":"pick","id":"gev"}') == {
        "type": "pick",
        "id": "gev",
    }

    match = re.search(r"<script>([\s\S]+?)</script>", html)
    assert match is not None
    node = shutil.which("node")
    if node:
        js_path = tmp_path / "hybrid_center_check.js"
        js_path.write_text(match.group(1), encoding="utf-8")
        proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_native_hud_hybrid_center_bridge_and_safe_fallback(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication, QWidget

    import ui_components.native_hud as native_hud_mod

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    calls: list[tuple[str, tuple]] = []

    class FakeHtmlCenter(QWidget):
        def __init__(
            self,
            modules,
            deps,
            data_sections=None,
            *,
            on_message,
            on_fatal_fallback=None,
            parent=None,
        ):
            super().__init__(parent)
            self._on_message = on_message
            self._on_fatal_fallback = on_fatal_fallback

        def pick(self, mid):
            calls.append(("pick", (mid,)))

        def open_system(self, mid):
            calls.append(("open_system", (mid,)))

        def trigger_pulse(self, src, dst):
            calls.append(("trigger_pulse", (src, dst)))

        def set_amp(self, level):
            calls.append(("set_amp", (level,)))

        def set_top_view(self, on):
            calls.append(("set_top_view", (on,)))

        def set_state(self, state):
            calls.append(("set_state", (state,)))

        def set_stats(self, cpu, ram, gpu):
            calls.append(("set_stats", (cpu, ram, gpu)))

        def set_full_stats(self, metrics):
            calls.append(("set_full_stats", (sorted(metrics.keys()),)))

        def set_plugins(self, items):
            calls.append(("set_plugins", (list(items),)))

        def set_active_panel(self, panel):
            calls.append(("set_active_panel", (panel,)))

        def set_paused(self, paused):
            calls.append(("set_paused", (paused,)))

        def shutdown(self):
            calls.append(("shutdown", ()))

    monkeypatch.setattr(native_hud_mod, "HybridHtmlCenterView", FakeHtmlCenter)
    hud = native_hud_mod.NativeJarvisHud(use_html_center=True)
    try:
        assert hud.is_html_center_active is True
        assert hud._header_frame.isHidden() is True
        assert hud._bar_frame.isHidden() is True
        assert hud._left_panel.isHidden() is True
        assert hud._right_panel.isHidden() is True
        assert hud._chat_panel.isHidden() is False
        assert "IBRIDO" in hud._title_label.text()

        # Simulate HTML5 center click events -> update native PyQt6 detail card & orbital
        hud._handle_html_center_message({"type": "pick", "id": "gev"})
        assert MODULES_BY_ID["gev"]["nm"] in hud._pop_title.text()
        assert hud._detail_card.isHidden() is False

        hud._handle_html_center_message({"type": "pick_sub", "id": "gev", "index": 0})
        assert "componente 1" in hud._pop_title.text()

        hud._handle_html_center_message({"type": "open_system", "id": "gev"})
        assert hud.orbital.view_id == "gev"
        assert ("open_system", ("gev",)) in calls

        # Runtime updates mirror to HTML5 center
        hud.set_state("thinking")
        assert ("set_state", ("THINKING",)) in calls
        hud.set_plugins(["demo-plugin"])
        assert ("set_plugins", (["demo-plugin"],)) in calls

        hud.update_stats({"cpu": 55, "ram": 62, "gpu": 18})
        assert ("set_stats", (55, 62, 18)) in calls
        assert any(name == "set_full_stats" for name, _ in calls)

        exported_calls = []
        monkeypatch.setattr(hud, "export_data_json", lambda: exported_calls.append(True))
        hud._handle_html_center_message({"type": "export_json"})
        assert exported_calls == [True]

        # Panel drawer starts hidden and opens onto the clicked robotic ring panel
        assert hud._right_panel.isHidden() is True
        hud._handle_html_center_message({"type": "open_panel", "panel": "dati"})
        assert hud._right_panel.isHidden() is False
        assert hud.tabs.currentIndex() == 1
        assert ("set_active_panel", ("dati",)) in calls
        hud._handle_html_center_message({"type": "open_panel", "panel": "dati"})
        assert hud._right_panel.isHidden() is True
        assert ("set_active_panel", (None,)) in calls

        # 2D Safe button switches to native QPainter canvas and pauses HTML center
        hud._low_cpu_btn.click()
        assert hud.is_html_center_active is False
        assert "NATIVO" in hud._title_label.text()
        assert ("set_paused", (True,)) in calls

        # Toggling off restores HTML5 center
        hud._low_cpu_btn.click()
        assert hud.is_html_center_active is True
        assert ("set_paused", (False,)) in calls

        # Fatal WebEngine crash falls back automatically to native PyQt6 canvas
        hud._fallback_to_native_center()
        assert hud.is_html_center_active is False
    finally:
        hud.stop_timers()
        assert ("shutdown", ()) in calls
        hud.close()


def test_native_hud_audio_level_from_background_thread_is_safe(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QThread
    from PyQt6.QtWidgets import QApplication, QWidget

    import ui_components.native_hud as native_hud_mod

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    gui_threads: list[bool] = []
    amps: list[float] = []

    class FakeHtmlCenter(QWidget):
        def __init__(
            self,
            modules,
            deps,
            data_sections=None,
            *,
            on_message,
            on_fatal_fallback=None,
            parent=None,
        ):
            super().__init__(parent)

        def pick(self, _mid):
            pass

        def open_system(self, _mid):
            pass

        def trigger_pulse(self, _src, _dst):
            pass

        def set_amp(self, level):
            gui_threads.append(QThread.currentThread() is self.thread())
            amps.append(level)

        def set_top_view(self, _on):
            pass

        def set_state(self, _state):
            pass

        def set_stats(self, _cpu, _ram, _gpu):
            pass

        def set_paused(self, _paused):
            pass

        def shutdown(self):
            pass

    monkeypatch.setattr(native_hud_mod, "HybridHtmlCenterView", FakeHtmlCenter)
    hud = native_hud_mod.NativeJarvisHud(use_html_center=True)
    try:
        errors: list[BaseException] = []

        def worker():
            try:
                for _ in range(20):
                    hud.set_audio_level(0.75)
            except BaseException as exc:
                errors.append(exc)

        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=2)
        assert not errors
        assert amps == []  # background thread must not touch GUI/WebEngine directly

        hud._flush_audio_level()
        app.processEvents()
        assert amps and amps[-1] == pytest.approx(0.75)
        assert all(gui_threads)
    finally:
        hud.stop_timers()
        hud.close()


def test_on_log_message_forwards_titlecase_jarvis_iris_and_errors(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    import ui as ui_module
    from ui_components.native_hud import NativeJarvisHud

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    hud = NativeJarvisHud(use_html_center=False)
    logs: list[str] = []
    states: list[str] = []
    fake_win = SimpleNamespace(
        _log=SimpleNamespace(append_log=logs.append),
        _native_hud=hud,
        _apply_state=states.append,
    )
    try:
        ui_module.MainWindow._on_log_message(fake_win, "You: ciao")
        ui_module.MainWindow._on_log_message(fake_win, "Jarvis: Buonasera!")
        ui_module.MainWindow._on_log_message(fake_win, "Iris: Operativa.")
        ui_module.MainWindow._on_log_message(fake_win, "ERR: microfono assente")

        plain = hud._chat_view.toPlainText()
        assert "[Tu] ciao" in plain
        assert "[JARVIS] Buonasera!" in plain
        assert "[JARVIS] Operativa." in plain
        assert "[Sistema] ERR: microfono assente" in plain
        assert states == ["ERROR"]
    finally:
        hud.stop_timers()
        hud.close()


def test_2d_safe_mode_loads_and_renders_jarvis_image(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QApplication

    from ui_components.native_hud import NativeOrbitalCanvas, _default_2d_safe_image_path

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    img_path = _default_2d_safe_image_path()
    assert img_path.exists()

    canvas = NativeOrbitalCanvas(safe_image_path=img_path)
    try:
        assert canvas._safe_pixmap is not None
        assert not canvas._safe_pixmap.isNull()
        canvas.resize(420, 320)
        canvas.set_low_cpu(True)

        target = QImage(420, 320, QImage.Format.Format_ARGB32)
        painter = QPainter(target)
        canvas.render(painter)
        painter.end()
    finally:
        canvas.stop_timer()
        canvas.close()


def test_robotic_ring_actions_and_main_window_dispatch(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    import ui as ui_module
    from ui_components.native_hud import NativeJarvisHud

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    actions: list[str] = []
    hud = NativeJarvisHud(use_html_center=False, on_system_action=actions.append)
    try:
        hud._handle_html_center_message({"type": "system_action", "action": "gev"})
        hud._handle_html_center_message({"type": "system_action", "action": "whiteboard"})
        assert actions == ["gev", "whiteboard"]

        assert hud.orbital.low_cpu is False
        hud._handle_html_center_message({"type": "system_action", "action": "toggle_2d_safe"})
        assert hud.orbital.low_cpu is True
    finally:
        hud.stop_timers()
        hud.close()

    # MainWindow._system_action routes "gev" and "whiteboard"
    called: list[str] = []
    fake_win = SimpleNamespace(
        show_gev_tab=lambda: called.append("show_gev_tab"),
        _open_native_whiteboard=lambda: called.append("open_whiteboard"),
        _log_sig=SimpleNamespace(emit=lambda msg: called.append(f"ERR:{msg}")),
    )
    ui_module.MainWindow._system_action(fake_win, "gev")
    ui_module.MainWindow._system_action(fake_win, "whiteboard")
    assert called == ["show_gev_tab", "open_whiteboard"]


def test_render_panels_hides_legacy_chrome_for_native_hud_and_live_stats(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    import ui as ui_module
    from ui_components.native_hud import NativeJarvisHud

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    hidden: list[str] = []
    sizes: list[list[int]] = []
    native_hud = NativeJarvisHud(use_html_center=False)
    fake_win = SimpleNamespace(
        _native_hud=native_hud,
        _hud_browser_view=object(),
        _hud_browser_loaded=False,
        _hud_cam_stack=SimpleNamespace(currentWidget=lambda: native_hud),
        _header_panel=SimpleNamespace(hide=lambda: hidden.append("header")),
        _content_panel=SimpleNamespace(hide=lambda: hidden.append("content")),
        _footer_panel=SimpleNamespace(hide=lambda: hidden.append("footer")),
        _docks={"x": SimpleNamespace(hide=lambda: hidden.append("dock"))},
        _center_split=SimpleNamespace(height=lambda: 800, setSizes=lambda s: sizes.append(s)),
    )
    try:
        ui_module.MainWindow._render_panels(fake_win)
        assert hidden == ["header", "content", "footer", "dock"]
        assert sizes == [[800, 0]]

        native_hud._poll_live_stats()
        assert native_hud._gauges["MEM"]._text != "N/D"
        assert native_hud._gauges["PROC"]._text != "N/D"
        assert native_hud._gauges["OS"]._text != "N/D"
    finally:
        native_hud.stop_timers()
        native_hud.close()


def test_jarvis_handle_native_hud_command_drives_rings_and_zoom(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication, QWidget

    import ui as ui_module
    import ui_components.native_hud as native_hud_mod

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    ring_calls: list[tuple[str, tuple]] = []
    sys_actions: list[str] = []

    class FakeCenter(QWidget):
        def __init__(self, modules, deps, data_sections=None, *, on_message, on_fatal_fallback=None, parent=None):
            super().__init__(parent)

        def pick(self, _mid):
            pass

        def open_system(self, _mid):
            pass

        def trigger_pulse(self, _src, _dst):
            pass

        def set_amp(self, _level):
            pass

        def set_top_view(self, _on):
            pass

        def set_state(self, _state):
            pass

        def set_stats(self, _cpu, _ram, _gpu):
            pass

        def set_full_stats(self, _metrics):
            pass

        def set_plugins(self, _items):
            pass

        def set_active_panel(self, panel):
            ring_calls.append(("set_active_panel", (panel,)))

        def open_ring(self, ring_id, section=None, sub_index=None):
            ring_calls.append(("open_ring", (ring_id, section, sub_index)))

        def close_ring(self):
            ring_calls.append(("close_ring", ()))

        def set_zoom(self, *, level=None, delta=None, reset=False):
            ring_calls.append(("set_zoom", (level, delta, reset)))

        def set_paused(self, _paused):
            pass

        def shutdown(self):
            pass

    monkeypatch.setattr(native_hud_mod, "HybridHtmlCenterView", FakeCenter)
    hud = native_hud_mod.NativeJarvisHud(
        use_html_center=True,
        on_system_action=sys_actions.append,
    )
    try:
        assert hud.handle_command("open_ring", ring="dati", section="moduli", sub_index=1) is True
        assert ("open_ring", ("dati", "moduli", 1)) in ring_calls

        assert hud.handle_command("open_ring", ring="azioni") is True
        assert ("open_ring", ("azioni", None, None)) in ring_calls

        hud.set_state("thinking")
        assert "#f5b041" in hud._chat_panel.styleSheet()
        hud.set_state("error")
        assert "#ff3355" in hud._chat_panel.styleSheet()
        hud.set_state("listening")
        assert "#34d399" in hud._chat_panel.styleSheet()

        assert hud.handle_command("zoom", level=1.5) is True
        assert ("set_zoom", (1.5, None, False)) in ring_calls

        assert hud.handle_command("open_panel", panel="sistema") is True
        assert hud._right_panel.isHidden() is False
        assert hud.tabs.currentIndex() == 2

        assert hud.handle_command("toggle_2d_safe", on=True) is True
        assert hud.is_html_center_active is False

        assert hud.handle_command("toggle_2d_safe", on=False) is True
        assert hud.is_html_center_active is True

        assert hud.handle_command("ring_action", target="gev") is True
        assert sys_actions == ["gev"]

        assert hud.handle_command("close_ring") is True
        assert ("close_ring", ()) in ring_calls
        assert hud._right_panel.isHidden() is True
    finally:
        hud.stop_timers()
        hud.close()

    emitted: list[dict] = []
    fake_jarvis = SimpleNamespace(
        _win=SimpleNamespace(_native_hud_cmd_sig=SimpleNamespace(emit=emitted.append))
    )
    for act, kw in (
        ("open_ring", {"ring": "sistema"}),
        ("close_ring", {}),
        ("zoom", {"delta": 0.25}),
        ("open_panel", {"panel": "dati"}),
        ("toggle_2d_safe", {"on": True}),
        ("ring_action", {"target": "whiteboard"}),
    ):
        assert ui_module.JarvisUI.handle_native_hud_command(fake_jarvis, act, **kw) is True
    assert [item["action"] for item in emitted] == [
        "open_ring",
        "close_ring",
        "zoom",
        "open_panel",
        "toggle_2d_safe",
        "ring_action",
    ]


def test_chat_capsule_design_size_cycle_clear_mic_and_bubbles(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from ui_components.native_hud import NativeJarvisHud

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    actions: list[str] = []
    hud = NativeJarvisHud(use_html_center=False, on_system_action=actions.append)
    try:
        assert hud._chat_panel.maximumWidth() > 10000
        assert hasattr(hud, "top_timeline")
        assert hasattr(hud, "clock_widget")
        assert hasattr(hud, "mini_rings")
        assert hasattr(hud, "system_bars")
        assert hud._chat_size_mode == "normal"
        assert hud._chat_panel.maximumHeight() == 124

        assert hud.cycle_chat_size() == "expanded"
        assert hud._chat_panel.maximumHeight() == 260
        assert hud.cycle_chat_size() == "compact"
        assert hud._chat_panel.maximumHeight() == 76
        assert hud.cycle_chat_size() == "normal"
        assert hud._chat_panel.maximumHeight() == 124

        hud._chat_mic_btn.click()
        assert actions == ["dictation"]

        # Discreet TaskRunner auto-shows during active tasks and hides when idle
        assert hud._task_row_widget.isHidden() is True
        hud.set_task_progress(45, "running")
        assert hud._task_row_widget.isHidden() is False
        hud.set_task_progress(0, "idle")
        assert hud._task_row_widget.isHidden() is True

        # Bubbles escape raw HTML and format inline code safely
        hud.append_chat("user", "Esegui `ls` <script>bad</script>")
        hud.append_chat("assistant", "Fatto `ok`")
        hud.append_chat("system", "ERR: microfono assente")
        plain = hud._chat_view.toPlainText()
        raw_html = hud._chat_view.toHtml()
        assert "[Tu] Esegui ls <script>bad</script>" in plain
        assert "[JARVIS] Fatto ok" in plain
        assert "[Sistema] ERR: microfono assente" in plain
        assert "<script>bad</script>" not in raw_html
        assert "Consolas" in raw_html and "#7af3ff" in raw_html
        formatted_snippet = _format_chat_html_text("Esegui `ls` <script>bad</script>")
        assert "<code" in formatted_snippet and "&lt;script&gt;" in formatted_snippet

        hud.clear_chat()
        assert hud._chat_view.toPlainText().strip() == ""
    finally:
        hud.stop_timers()
        hud.close()


def test_cockpit_widgets_parsers_integrity_and_dictation_toggle(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication, QDialog

    import ui as ui_module
    from ui_components.hud_widgets import (
        compute_system_integrity,
        parse_arp_table,
        parse_netsh_wlan_output,
        weather_code_to_label,
    )
    from ui_components.native_hud import NativeJarvisHud
    from ui_components.overlays import PluginManagerOverlay

    wlan = parse_netsh_wlan_output(
        "    SSID                   : CasaFibra_5G\n"
        "    Segnale                : 88%\n"
        "    Velocità di ricezione (Mbps): 866.7\n"
    )
    assert wlan["ssid"] == "CasaFibra_5G"
    assert wlan["signal_pct"] == 88
    assert wlan["rx_mbps"] == pytest.approx(866.7)

    hosts = parse_arp_table(
        "  192.168.1.1           aa-bb-cc-dd-ee-ff     dinamico\n"
        "  192.168.1.255         ff-ff-ff-ff-ff-ff     statico\n"
        "  224.0.0.22            01-00-5e-00-00-16     statico\n"
        "  192.168.1.42          11-22-33-44-55-66     dinamico\n"
    )
    assert hosts == ["192.168.1.1", "192.168.1.42"]

    assert compute_system_integrity(20.0, 40.0) == 100
    assert compute_system_integrity(90.0, 90.0) < 75
    assert compute_system_integrity(20.0, 40.0, has_error=True) == 75
    assert weather_code_to_label(0)[1] == "Sereno"
    assert weather_code_to_label(95)[1] == "Temporale"

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    hud = NativeJarvisHud(use_html_center=False)
    try:
        assert hud.brand_header is not None
        assert hud.wifi_radar is not None
        assert hud.live_log is not None
        assert hud.integrity_bar._value == 100
        assert hud.weather_widget is not None
        assert hud.sub_agents is not None
        assert hud.voice_wave is not None

        hud.append_system_log("SYS: radar attivo")
        assert "radar attivo" in hud.live_log._view.toPlainText()
        hud.update_stats({"cpu": 95, "ram": 95, "net": 2048})
        assert hud.integrity_bar._value < 75
        hud.sub_agents.set_agent_status("Writer", "ATTIVO")
        assert hud.sub_agents._rows["writer"][1].text() == "ATTIVO"

        # Dictation toggle alternates True -> False instead of repeating True
        toggled: list[bool] = []
        fake_win = SimpleNamespace(
            _dictation_active=False,
            _native_hud=hud,
            _toggle_dictation=lambda enabled: (
                toggled.append(enabled),
                setattr(fake_win, "_dictation_active", enabled),
                hud.set_dictation_active(enabled),
            ),
            _log_sig=SimpleNamespace(emit=lambda _m: None),
        )
        ui_module.MainWindow._system_action(fake_win, "dictation")
        assert toggled == [True]
        assert hud._chat_mic_btn.text() == "■"
        ui_module.MainWindow._system_action(fake_win, "dictation")
        assert toggled == [True, False]
        assert hud._chat_mic_btn.text() == "🎙"
    finally:
        hud.stop_timers()
        hud.close()

    overlay = PluginManagerOverlay([])
    assert isinstance(overlay, QDialog)
    overlay.close()


def test_guardrails_allow_arp_and_ipconfig_only_inside_trusted_internal(monkeypatch):
    from core import guardrails

    for exe, args in (
        ("arp", ["-a"]),
        ("arp.exe", ["-a"]),
        ("ipconfig", ["/all"]),
        ("ipconfig.exe", ["/all"]),
    ):
        with pytest.raises(PermissionError):
            guardrails.validate_command([exe, *args], internal=False)
        guardrails.validate_command([exe, *args], internal=True)

    calls: list[list[str]] = []

    def fake_original_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    orig_run = getattr(subprocess, "_original_run", subprocess.run)
    orig_popen = getattr(subprocess, "_original_popen", subprocess.Popen)
    monkeypatch.setattr(subprocess, "run", orig_run)
    monkeypatch.setattr(subprocess, "Popen", orig_popen)
    monkeypatch.setattr(subprocess, "_original_run", fake_original_run, raising=False)
    monkeypatch.setattr(subprocess, "_original_popen", orig_popen, raising=False)
    guardrails.install_subprocess_guards()

    with pytest.raises(PermissionError):
        subprocess.run(["arp", "-a"], capture_output=True, text=True)
    with pytest.raises(PermissionError):
        subprocess.run(["ipconfig", "/all"], capture_output=True, text=True)

    with guardrails.trusted_internal_subprocess():
        subprocess.run(["arp", "-a"], capture_output=True, text=True)
        subprocess.run(["ipconfig", "/all"], capture_output=True, text=True)

    assert calls == [["arp", "-a"], ["ipconfig", "/all"]]


def test_wifi_radar_widget_ethernet_arp_under_guards_and_stale_signal_reset(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QApplication

    import ui_components.hud_widgets as hud_widgets_mod
    from core import guardrails

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    italian_arp_output = (
        "\nInterfaccia: 192.168.1.100 --- 0x3\n"
        "  Indirizzo Internet    Indirizzo fisico      Tipo\n"
        "  192.168.1.1           74-4d-28-e8-a7-47     dinamico\n"
        "  192.168.1.101         84-c8-a0-ce-48-bc     dinamico\n"
        "  192.168.1.110         08-57-fb-d4-e3-cc     dinamico\n"
        "  192.168.1.121         f0-a6-54-7a-b1-c1     dinamico\n"
        "  192.168.1.127         f4-4e-b4-4a-82-f3     dinamico\n"
        "  192.168.1.202         10-f6-0a-26-67-c7     dinamico\n"
        "  192.168.1.255         ff-ff-ff-ff-ff-ff     statico\n"
        "  224.0.0.22            01-00-5e-00-00-16     statico\n"
        "  239.255.255.250       01-00-5e-7f-ff-fa     statico\n"
        "  255.255.255.255       ff-ff-ff-ff-ff-ff     statico\n"
        "\nInterfaccia: 192.168.56.1 --- 0xc\n"
        "  Indirizzo Internet    Indirizzo fisico      Tipo\n"
        "  192.168.56.255        ff-ff-ff-ff-ff-ff     statico\n"
        "  224.0.0.22            01-00-5e-00-00-16     statico\n"
    )

    recorded_calls: list[tuple[list[str], dict]] = []

    def fake_original_run(cmd, *args, **kwargs):
        recorded_calls.append((list(cmd), dict(kwargs)))
        if cmd[0] == "netsh":
            return subprocess.CompletedProcess(
                cmd,
                1,
                stdout="La funzione WlanQueryInterface restituisce l'errore 5.",
                stderr="",
            )
        if cmd[0] == "arp":
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=italian_arp_output,
                stderr="",
            )
        raise AssertionError(f"Unexpected command: {cmd}")

    orig_run = getattr(subprocess, "_original_run", subprocess.run)
    orig_popen = getattr(subprocess, "_original_popen", subprocess.Popen)
    monkeypatch.setattr(subprocess, "run", orig_run)
    monkeypatch.setattr(subprocess, "Popen", orig_popen)
    monkeypatch.setattr(subprocess, "_original_run", fake_original_run, raising=False)
    monkeypatch.setattr(subprocess, "_original_popen", orig_popen, raising=False)
    guardrails.install_subprocess_guards()

    monkeypatch.setattr(hud_widgets_mod.platform, "system", lambda: "Windows")

    radar = hud_widgets_mod.WifiRadarWidget()
    try:
        radar._scanning = True
        radar._run_scan_bg()
        app.processEvents()

        assert len(recorded_calls) == 2
        assert recorded_calls[0][0] == ["netsh", "wlan", "show", "interfaces"]
        assert recorded_calls[0][1].get("encoding") == "oem"
        assert recorded_calls[0][1].get("errors") == "replace"
        assert recorded_calls[1][0] == ["arp", "-a"]
        assert recorded_calls[1][1].get("encoding") == "oem"
        assert recorded_calls[1][1].get("errors") == "replace"

        assert len(radar._hosts) == 8
        assert [ip for _, _, ip in radar._hosts] == [
            "192.168.1.1",
            "192.168.1.100",
            "192.168.1.101",
            "192.168.1.110",
            "192.168.1.121",
            "192.168.1.127",
            "192.168.1.202",
            "192.168.56.1",
        ]
        assert radar._info_label.text() == "CONTACTS: 8"
        assert radar._ssid == "LAN / Ethernet"
        assert radar._signal_pct == 100
        assert "LAN / Ethernet" in radar.toolTip()
        assert "Wi-Fi · Segnale --" not in radar.toolTip()

        # Render all 8 host blips and labels cleanly
        radar.resize(220, 190)
        target = QImage(220, 190, QImage.Format.Format_ARGB32)
        painter = QPainter(target)
        radar._canvas.render(painter)
        painter.end()

        # Even if netsh raises an exception, arp -a still populates hosts
        def fake_netsh_exc(cmd, *args, **kwargs):
            if cmd[0] == "netsh":
                raise RuntimeError("wlan service unavailable")
            return subprocess.CompletedProcess(cmd, 0, stdout=italian_arp_output, stderr="")

        monkeypatch.setattr(subprocess, "_original_run", fake_netsh_exc, raising=False)
        radar._hosts = []
        radar._scanning = True
        radar._run_scan_bg()
        app.processEvents()
        assert len(radar._hosts) == 8

        # Stale Wi-Fi signal % and SSID are cleared when both SSID and ARP hosts are empty
        radar._apply_scan_result({
            "wlan": {"ssid": "CasaFibra_5G", "signal_pct": 88},
            "hosts": ["192.168.1.1"],
        })
        assert radar._ssid == "CasaFibra_5G"
        assert radar._signal_pct == 88

        radar._apply_scan_result({"wlan": {}, "hosts": []})
        assert radar._signal_pct == 0
        assert radar._ssid == "Wi-Fi"
        assert radar._info_label.text() == "CONTACTS: 0"
        assert "Segnale --" in radar.toolTip()
    finally:
        radar.stop_timers()
        radar.close()
