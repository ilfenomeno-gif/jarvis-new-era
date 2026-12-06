from __future__ import annotations

import zipfile

from PyQt6.QtWidgets import QApplication

from ui_components.hud_widgets import WifiRadarWidget
from ui_components.lab_ide import JarvisLabIdeWidget
from ui_components.native_hud import NativeJarvisHud


def test_lab_ide_folder_tree_binary_decode_convert_and_slash_commands(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr("core.file_decoder._DEFAULT_EXPORTS_DIR", tmp_path / "exports")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    proj = tmp_path / "my_project"
    sub = proj / "sub"
    sub.mkdir(parents=True)
    f1 = proj / "alpha.py"
    f1.write_text("def greet():\n    return 'ciao'\n", encoding="utf-8")
    f2 = sub / "notes.md"
    f2.write_text("# Appunti\nTest sottocartella\n", encoding="utf-8")
    f_zip = tmp_path / "archive.zip"
    with zipfile.ZipFile(f_zip, "w") as zf:
        zf.writestr("inner/config.json", '{"ok": true}')

    sent: list[str] = []
    ide = JarvisLabIdeWidget(on_send_text=sent.append)
    try:
        # Import entire folder recursively + standalone zip binary
        added = ide.import_files([proj, f_zip, f1])
        assert len(added) == 3
        assert len(ide.imported_paths()) == 3
        assert ide._file_tree.topLevelItemCount() == 2  # 'my_project' folder + 'archive.zip'
        assert ide._editor_tabs.count() == 3

        # Binary zip tab shows decoded archive listing (not raw ZIP bytes)
        zip_tab = ide._tab_by_path[str(f_zip.resolve())]
        assert "inner/config.json" in zip_tab.toPlainText()

        # Slash command /albero, /mcp, /agenti
        tree_txt = ide.send_to_jarvis("/albero")
        assert tree_txt and "my_project/sub/notes.md" in tree_txt
        assert "MCP attivi" in (ide.send_to_jarvis("/mcp") or "")
        assert "Sub-agenti" in (ide.send_to_jarvis("/agenti") or "")

        # Slash command /convert md creates & opens a new Markdown tab
        conv_res = ide.send_to_jarvis("/convert md")
        assert conv_res and conv_res.endswith("_converted.md")
        assert ide._editor_tabs.count() == 4

        # Slash command /plan expands cleanly and forwards decoded files to JARVIS
        prompt = ide.send_to_jarvis("/plan focus sicurezza")
        assert prompt is not None and len(sent) == 1
        assert "piano tecnico" in sent[0]
        assert "alpha.py" in sent[0]
        assert "inner/config.json" in sent[0]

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

        hud.set_active_page("whiteboard")
        assert hud._active_page == "whiteboard"
        assert hud.whiteboard_page._page_tabs.count() == 1
        assert bool(hud.whiteboard_page._current_svg)

        assert hud.whiteboard_page.generate_quick_map("timeline") is True
        assert hud.whiteboard_page._page_tabs.count() == 2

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
        assert len(targets) == 3

        rx, ry, _, _ = targets[0]
        idx0, tip0 = radar._canvas.tooltip_for_point(rx, ry)
        assert idx0 == 0 and "FibraCasa_5G" in tip0 and "88%" in tip0

        hx, hy, _, ip = targets[1]
        idx1, tip1 = radar._canvas.tooltip_for_point(hx, hy)
        assert idx1 == 1 and "FibraCasa_5G" in tip1 and ip in tip1

        idx_none, tip_none = radar._canvas.tooltip_for_point(2.0, 2.0)
        assert idx_none == -1 and tip_none == ""
    finally:
        radar.stop_timers()
        radar.close()


def test_lab_isolated_chats_enter_submit_3d_ui_and_watchdog(monkeypatch):
    """Verify isolated chat channels, Enter vs Shift+Enter submit, Arc reactor, 3D asset & watchdog."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtTest import QTest

    import main
    from runtime.command_queue import QueueCommandState

    sent: list[str] = []
    hud = NativeJarvisHud(on_send_text=sent.append)
    try:
        # Cockpit chat stays strictly in cockpit
        assert hud.set_active_page("cockpit") == "cockpit"
        assert hud._chat_panel.isHidden() is False
        hud.append_chat("assistant", "Solo in cockpit")
        assert "Solo in cockpit" in hud._chat_view.toPlainText()
        assert "Solo in cockpit" not in hud.lab_ide._chat_view.toPlainText()

        # Lab page hides cockpit panel and keeps lab messages strictly inside lab_ide (100% opaque armor UI)
        assert hud.set_active_page("lab") == "lab"
        assert hud._chat_panel.isHidden() is True
        assert hud.windowOpacity() == 1.0
        assert not hasattr(hud, "_holo_btn")
        assert hud.lab_ide.arc_reactor.width() == 58

        hud.append_chat("assistant", "Risposta solo nel lab IDE")
        assert "Risposta solo nel lab IDE" in hud.lab_ide._chat_view.toPlainText()
        assert "Risposta solo nel lab IDE" not in hud._chat_view.toPlainText()

        # Shift+Enter inserts newline without sending; plain Enter submits immediately
        hud.lab_ide._prompt_input.setPlainText("ciao lab")
        QTest.keyClick(hud.lab_ide._prompt_input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        assert sent == []
        assert "\n" in hud.lab_ide._prompt_input.toPlainText()

        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
        hud.lab_ide._prompt_input.keyPressEvent(ev)
        assert any("ciao lab" in m for m in sent)
        assert hud.lab_ide._prompt_input.toPlainText().strip() == ""

        hud.clear_chat("lab")
        assert hud.lab_ide._chat_view.toPlainText().strip() == ""
        assert "Solo in cockpit" in hud._chat_view.toPlainText()

        # Whiteboard channel updates status banner instead of cockpit/lab chat
        assert hud.set_active_page("whiteboard") == "whiteboard"
        assert hud.whiteboard_page.request_topic_map("mind_map", "Filosofia") is True
        assert "Filosofia" in hud.whiteboard_page._current_svg
        assert "Filosofia" not in hud._chat_view.toPlainText()
        assert "Filosofia" not in hud.lab_ide._chat_view.toPlainText()

        # Watchdog adaptive timeout & touch()
        assert main.JarvisLive._command_timeout_for("ciao") == main._COMMAND_IDLE_TIMEOUT_SECONDS
        assert main.JarvisLive._command_timeout_for("fai mappa concettuale epoca romana") >= 60.0
        assert main.JarvisLive._command_timeout_for("x" * 350) >= 75.0
        live = object.__new__(main.JarvisLive)
        state = QueueCommandState("default", 20.0, 20.0, task_id="t1")
        live._active_queue_command = state
        old_ts = state.started_at
        live._touch_active_queue_command()
        assert state.started_at >= old_ts
    finally:
        hud.stop_timers()
        hud.close()


def test_mark58_deck_layout_states_gauges_dock_and_drop(monkeypatch):
    """Verify Mark-LVIII Deck panels, reactive SPEAKING/MUTED states, gauges & bottom dock actions."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    sys_actions: list[str] = []
    hud = NativeJarvisHud(on_system_action=sys_actions.append)
    try:
        assert hud.m58_header is not None
        assert hud.m58_dock is not None
        assert hud.deck_canvas is not None
        assert set(hud.m58_gauges) == {"CPU", "MEMORY", "GPU", "DISK"}

        hud.update_stats({"cpu": 10, "ram": 72, "gpu": 13, "disk": 99, "net": 146_000})
        assert hud.m58_gauges["CPU"]._text == "10%"
        assert hud.m58_gauges["MEMORY"]._text == "72%"
        assert hud.m58_gauges["GPU"]._text == "13%"
        assert hud.m58_gauges["DISK"]._text == "99%"

        hud.set_state("SPEAKING")
        assert hud.deck_canvas.speaking is True and hud.deck_canvas.muted is False
        assert "MIC ACTIVE" in hud._mic_toggle_btn.text()

        hud.set_state("MUTED")
        assert hud.deck_canvas.muted is True and hud.deck_canvas.speaking is False
        assert "MIC MUTED" in hud._mic_toggle_btn.text()

        # RADAR & ROUTINES header toggles
        hud._win_radar_btn.click()
        assert hud._win_radar_stack.currentIndex() == 1
        hud._routines_btn.click()
        assert hud._tasks_routines_stack.currentIndex() == 1

        # Bottom dock drives BOARD, IDE, CONTROLS, MUTE, INTERRUPT & setup actions
        hud.m58_dock.buttons["board"].click()
        assert hud._active_page == "whiteboard"
        hud.m58_dock.buttons["ide"].click()
        assert hud._active_page == "lab"
        hud.m58_dock.buttons["controls"].click()
        assert hud._active_page == "cockpit"
        hud.m58_dock.buttons["controls"].click()
        assert hud._right_panel.isHidden() is False

        hud.m58_dock.buttons["gev"].click()
        hud.m58_dock.buttons["screen"].click()
        hud._mic_toggle_btn.click()
        hud._interrupt_btn.click()
        assert sys_actions[-4:] == ["gev", "fullscreen", "mute", "interrupt"]
    finally:
        hud.stop_timers()
        hud.close()


def test_lab_ide_code_editor_run_test_lint_autocomplete_and_find_replace(monkeypatch, tmp_path):
    """Verify full IDE coding loop: create, edit, Jedi autocomplete, find/replace, lint, run & pytest."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    from ui_components.lab_editor import CodeEditorWidget

    proj = tmp_path / "mini_proj"
    proj.mkdir()
    sent: list[str] = []
    ide = JarvisLabIdeWidget(on_send_text=sent.append)
    try:
        mod_code = (
            '"""Modulo calcolo."""\n\n'
            "from __future__ import annotations\n\n\n"
            "def compute_score(x: int) -> int:\n"
            "    raw_val = x * 2\n"
            "    return raw_val + 1\n\n\n"
            'if __name__ == "__main__":\n'
            '    print(f"OUT={compute_score(5)}")\n'
        )
        mod_path = ide.create_new_file("calc_mod.py", directory=proj, content=mod_code)
        ed = ide.active_editor()
        assert isinstance(ed, CodeEditorWidget)
        assert ed.is_dirty() is False

        # Jedi autocomplete finds local function
        assert "compute_score" in ed.get_completions("comp")

        # Find & replace marks buffer dirty and syncs live to JARVIS prompt
        assert ed.replace_all("raw_val", "scaled") == 2
        assert ed.is_dirty() is True
        idx = ide._editor_tabs.currentIndex()
        assert ide._editor_tabs.tabText(idx).startswith("● ")
        prompt = ide.build_jarvis_prompt("Spiega")
        assert "scaled" in prompt

        # Lint & run directly inside IDE (auto-saves file)
        assert ide.lint_active_file(wait=True) == 0
        assert ed.is_dirty() is False
        assert ide.run_active_file(wait=True) == 0
        assert "OUT=11" in ide._last_run_output

        # Create test file and run pytest inside IDE
        test_code = (
            "from calc_mod import compute_score\n\n\n"
            "def test_compute_score() -> None:\n"
            "    assert compute_score(5) == 11\n"
        )
        ide.create_new_file("test_calc_mod.py", directory=proj, content=test_code)
        assert ide.run_tests(wait=True) == 0
        assert "1 passed" in ide._last_run_output

        # Explorer filter narrows tree items
        ide._tree_filter.setText("test_calc")
        assert ide._file_tree.topLevelItemCount() == 1
        ide._tree_filter.clear()
        assert ide._file_tree.topLevelItemCount() == 2

        # /applica extracts code block from last assistant reply
        ide.append_chat(
            "assistant",
            "Ecco la versione:\n```python\ndef ping() -> str:\n    return 'pong'\n```",
        )
        assert ide.send_to_jarvis("/applica") == "applied"
        assert "def ping()" in (ide.active_editor().toPlainText() if ide.active_editor() else "")
        assert mod_path.is_file()
    finally:
        ide.stop_timers()
        ide.close()



