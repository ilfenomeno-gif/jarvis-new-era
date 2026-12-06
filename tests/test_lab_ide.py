from __future__ import annotations

from PyQt6.QtWidgets import QApplication

from ui_components.hud_widgets import WifiRadarWidget
from ui_components.lab_ide import JarvisLabIdeWidget
from ui_components.native_hud import NativeJarvisHud


def test_lab_ide_imports_multiple_files_handles_binary_and_sends_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    f1 = tmp_path / "alpha.py"
    f1.write_text("def greet():\n    return 'ciao'\n", encoding="utf-8")
    f2 = tmp_path / "notes.md"
    f2.write_text("# Appunti\nTest multipagina\n", encoding="utf-8")
    f_bin = tmp_path / "sample.bin"
    f_bin.write_bytes(b"\x00\x01\x02\x03BIN")

    sent: list[str] = []
    ide = JarvisLabIdeWidget(on_send_text=sent.append)
    try:
        added = ide.import_files([f1, f2, f_bin, f1])  # duplicate f1 ignored
        assert len(added) == 3
        assert len(ide.imported_paths()) == 3
        assert ide._file_list.count() == 3
        assert ide._editor_tabs.count() == 3
        assert "alpha.py" in ide._editor_tabs.tabText(0)
        assert "3 file pronti" in ide._status_lbl.text()

        # Verify binary tab displays hex preview rather than crashing
        bin_widget = ide._tab_by_path[str(f_bin.resolve())]
        assert "File binario" in bin_widget.toPlainText()

        prompt = ide.send_to_jarvis("Analizza questi file.")
        assert prompt is not None
        assert len(sent) == 1
        assert "alpha.py" in sent[0]
        assert "notes.md" in sent[0]
        assert "def greet" in sent[0]

        ide.clear_files()
        assert ide.imported_paths() == []
        assert ide._editor_tabs.count() == 1
    finally:
        ide.close()


def test_hud_three_page_navigation_and_whiteboard_multipages(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    sent: list[str] = []
    hud = NativeJarvisHud(use_html_center=False, on_send_text=sent.append)
    try:
        assert hud._active_page == "cockpit"

        # Opening whiteboard guarantees a non-empty initial map
        hud.set_active_page("whiteboard")
        assert hud._active_page == "whiteboard"
        assert hud.whiteboard_page._page_tabs.count() == 1
        assert bool(hud.whiteboard_page._current_svg)

        # Creating another quick map adds a second tab/page cleanly
        assert hud.whiteboard_page.generate_quick_map("timeline") is True
        assert hud.whiteboard_page._page_tabs.count() == 2

        # Importing files in Lab IDE and sending prompt forwards to on_send_text
        hud.set_active_page("lab")
        assert hud._active_page == "lab"
        assert hud.handle_command("reveal", on=True) is True
        assert hud._active_page == "cockpit"
    finally:
        hud.stop_timers()
        hud.close()


def test_radar_hover_tooltip_shows_network_name_and_host_ip(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    radar = WifiRadarWidget()
    try:
        radar.resize(220, 200)
        radar._canvas.resize(200, 160)
        radar.set_net_rate("12 KB/s")
        radar._apply_scan_result(
            {
                "wlan": {"ssid": "FibraCasa_5G", "signal_pct": 88},
                "hosts": ["192.168.1.1", "192.168.1.42"],
                "net_name": "",
            }
        )
        targets = radar._canvas._compute_targets()
        assert len(targets) == 3  # router + 2 hosts

        # Hover center router dot
        rx, ry, _, _ = targets[0]
        idx0, tip0 = radar._canvas.tooltip_for_point(rx, ry)
        assert idx0 == 0
        assert "FibraCasa_5G" in tip0
        assert "88%" in tip0

        # Hover LAN host dot
        hx, hy, _, ip = targets[1]
        idx1, tip1 = radar._canvas.tooltip_for_point(hx, hy)
        assert idx1 == 1
        assert "FibraCasa_5G" in tip1
        assert ip in tip1

        # Far corner returns no target
        idx_none, tip_none = radar._canvas.tooltip_for_point(2.0, 2.0)
        assert idx_none == -1 and tip_none == ""
    finally:
        radar.stop_timers()
        radar.close()
