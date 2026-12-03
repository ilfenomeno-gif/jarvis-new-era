from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from ui_components.hud_host import on_hud_browser_load_finished


def test_hud_html_avoids_compositor_blur_drop_shadow_and_zoom_thrashing():
    html = (
        Path(__file__).resolve().parents[1] / "core" / "jarvis_hud.html"
    ).read_text(encoding="utf-8")

    assert "backdrop-filter:blur" not in html
    assert "contain:layout style paint" not in html
    assert "filter:drop-shadow" not in html
    assert '.style.zoom=' not in html
    assert "transform:translateZ(0)" in html
    assert "syncSymbiosisStatus" in html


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
    window._hud_reload_timer.stop.assert_called_once_with()
    window._clock_tmr.stop.assert_called_once_with()
