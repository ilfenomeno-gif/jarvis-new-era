from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PyQt6.QtWebEngineCore import QWebEnginePage

from ui_components.hud_host import (
    on_hud_browser_load_finished,
    on_hud_render_process_terminated,
)


def test_hud_html_avoids_compositor_blur_drop_shadow_and_zoom_thrashing():
    html = (
        Path(__file__).resolve().parents[1] / "core" / "jarvis_hud.html"
    ).read_text(encoding="utf-8")

    assert "backdrop-filter:blur" not in html
    assert "contain:layout style paint" not in html
    assert "filter:drop-shadow" not in html
    assert ".style.zoom=" not in html
    assert "clip-path:polygon" not in html
    assert "body::before{" not in html
    assert "body::after{" not in html
    assert "transform:translateZ(0)" in html
    assert "isolation:isolate" in html
    assert "syncSymbiosisStatus" in html


def test_hud_html_has_resilient_2d_fallback_lazy_systems_and_webgl_recovery():
    html = (
        Path(__file__).resolve().parents[1] / "core" / "jarvis_hud.html"
    ).read_text(encoding="utf-8")

    assert "function ensureSystem(" in html
    assert "webglcontextlost" in html
    assert 'id="perfMode"' in html
    assert "low-gpu" in html
    assert 'typeof THREE!=="undefined"' in html


def test_on_hud_browser_load_finished_pauses_legacy_qt_timers():
    window = SimpleNamespace(
        _hud_browser_requested=True,
        _hud_browser_loaded=False,
        _hud_cam_stack=MagicMock(),
        _hud_browser_view=object(),
        _main_content_stack=MagicMock(),
        _browser_split=object(),
        _header_panel=MagicMock(),
        _content_panel=MagicMock(),
        _footer_panel=MagicMock(),
        _center_split=MagicMock(height=MagicMock(return_value=900)),
        setWindowTitle=MagicMock(),
        _hud_reload_timer=MagicMock(),
        _clock_tmr=MagicMock(),
        _log_sig=MagicMock(),
    )

    on_hud_browser_load_finished(window, True)

    assert window._hud_browser_loaded is True
    assert window._hud_render_retries == 0
    window._hud_reload_timer.stop.assert_called_once_with()
    window._clock_tmr.stop.assert_called_once_with()


def test_on_hud_render_process_terminated_reloads_bounded_times():
    window = SimpleNamespace(
        _hud_browser_url="http://127.0.0.1:8765/",
        _hud_browser_view=MagicMock(),
        _hud_browser_requested=False,
        _log_sig=MagicMock(),
    )

    normal = QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus
    abnormal = QWebEnginePage.RenderProcessTerminationStatus.AbnormalTerminationStatus

    assert on_hud_render_process_terminated(window, normal, 0) is False
    window._hud_browser_view.load.assert_not_called()

    assert on_hud_render_process_terminated(window, abnormal, 1) is True
    assert on_hud_render_process_terminated(window, abnormal, 1) is True
    assert on_hud_render_process_terminated(window, abnormal, 1) is True
    assert window._hud_browser_view.load.call_count == 3

    assert on_hud_render_process_terminated(window, abnormal, 1) is False
    assert window._hud_browser_view.load.call_count == 3
