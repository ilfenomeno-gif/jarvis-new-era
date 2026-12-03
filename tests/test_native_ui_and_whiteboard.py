from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from core.study_maps import generate_study_map
from ui_components.hud_host import use_html_hud

pytestmark = pytest.mark.isolated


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
    browser = object()
    window = SimpleNamespace(
        hud=hud,
        _hud_browser_view=browser,
        _hud_browser_requested=False,
        _hud_browser_loaded=False,
    )

    monkeypatch.delenv("JARVIS_HTML_HUD", raising=False)
    assert ui_module.MainWindow._active_hud_widget(window) is hud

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
    png_bytes = png_file.read_bytes()
    assert png_bytes.startswith(b"\x89PNG")

    board.close_board()
    assert closed == [True]
    board.close()


def test_main_ui_starts_in_native_hud_by_default(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.delenv("JARVIS_HTML_HUD", raising=False)
    from PyQt6.QtWidgets import QApplication

    import ui as ui_module

    app = QApplication.instance() or QApplication(sys.argv)
    assert app is not None

    jarvis = ui_module.JarvisUI("")
    win = jarvis._win
    assert win._hud_cam_stack.currentWidget() is win.hud
    assert jarvis.handle_native_hud_command("open_system", id="core") is False
    assert jarvis.handle_native_hud_command("study_board_show", title="X", svg="<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'/>") is True
    app.processEvents()
    win._layout_timer.stop()
    win.close()
