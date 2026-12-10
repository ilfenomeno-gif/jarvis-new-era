from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

from ui_components.native_hud import NativeJarvisHud  # imports QtWebEngine before any QApplication exists

pytestmark = pytest.mark.isolated

WAIT = 5


def _app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication(sys.argv)


def _running(name, pct, elapsed, step="implementer: scrivi il file"):
    return {"project_name": name, "status": "running", "progress_percentage": pct,
            "elapsed_time": elapsed, "current_step": step}


class Feed:
    """Scripted stand-in for run_swarm status."""

    def __init__(self):
        self.processes: list[dict] = []
        self.recent: list[dict] = []
        self.fail = False

    def __call__(self):
        if self.fail:
            raise RuntimeError("backend down")
        return {"ok": True, "active_processes": len(self.processes), "processes": self.processes, "recent": self.recent}


def _wait_for(app, condition, timeout=WAIT):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end and not condition():
        app.processEvents()
        time.sleep(0.01)


def _close(panel, app):
    panel.stop_timers()
    panel.close()
    panel.deleteLater()
    app.processEvents()


def test_format_elapsed():
    from ui_components.background_tasks import format_elapsed

    assert format_elapsed(0) == "00:00"
    assert format_elapsed(90.7) == "01:30"
    assert format_elapsed(4503) == "75:03"
    assert format_elapsed(None) == "--:--"


def test_widget_tracks_progress_then_shows_completed_with_report_link(monkeypatch, tmp_path):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskPanel

    report = tmp_path / "r.md"
    report.write_text("# r", encoding="utf-8")
    opened = []
    feed = Feed()
    feed.processes = [_running("demo", 33.3, 90)]
    panel = BackgroundTaskPanel(poll=feed, opener=opened.append)
    try:
        assert panel.isHidden()
        panel.track("demo")
        row = panel.rows["demo"]
        assert not panel.isHidden() and panel._timer.isActive()
        assert row.bar.value() == 33 and row.percent.text() == "33%"
        assert row.elapsed.text() == "01:30" and "implementer: scrivi il file" in row.step.text()

        feed.processes = [_running("demo", 75, 125.2, "reviewer: controlla")]
        panel.refresh()
        assert (row.bar.value(), row.elapsed.text()) == (75, "02:05") and "reviewer" in row.step.text()

        feed.processes = []
        feed.recent = [{"project_name": "demo", "status": "completed", "elapsed_time": 130.0, "report": str(report)}]
        panel.refresh()
        assert row.finished and row.percent.text() == "Completato" and row.bar.value() == 100
        assert row.elapsed.text() == "02:10" and "Apri il report" in row.step.text()
        assert not panel._timer.isActive()  # nothing left to poll
        row._open_report()
        assert opened == []  # deferred out of the click handler
        _wait_for(app, lambda: opened)
        assert len(opened) == 1 and Path(opened[0].toLocalFile()) == report
    finally:
        _close(panel, app)


def test_widget_shows_failure_and_ignores_non_markdown_report(monkeypatch, tmp_path):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskPanel

    secret = tmp_path / "x.exe"
    secret.write_text("x", encoding="utf-8")
    opened = []
    feed = Feed()
    feed.recent = [{"project_name": "bad", "status": "failed", "elapsed_time": 5, "report": str(secret)}]
    panel = BackgroundTaskPanel(poll=feed, opener=opened.append)
    try:
        panel.track("bad")
        row = panel.rows["bad"]
        assert row.finished and row.percent.text() == "Fallito"
        row._open_report()
        _wait_for(app, lambda: False, timeout=0.5)
        assert opened == []
    finally:
        _close(panel, app)


def test_widget_handles_several_tasks_and_a_task_ending_while_others_run(monkeypatch):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskPanel

    feed = Feed()
    feed.processes = [_running("a", 10, 5), _running("b", 20, 6)]
    panel = BackgroundTaskPanel(poll=feed)
    try:
        panel.track("a")
        panel.track("b")
        panel.track("a")  # already tracked: no duplicate row
        assert set(panel.rows) == {"a", "b"}
        feed.processes = [_running("b", 60, 30)]
        feed.recent = [{"project_name": "a", "status": "completed", "elapsed_time": 29, "report": ""}]
        panel.refresh()
        assert panel.rows["a"].finished and not panel.rows["b"].finished
        assert panel.rows["b"].bar.value() == 60 and panel._timer.isActive()
        panel.rows["a"].close_btn.click()
        assert set(panel.rows) == {"b"}
    finally:
        _close(panel, app)


def test_widget_survives_a_failing_poll_and_gives_up_on_vanished_tasks(monkeypatch):
    app = _app(monkeypatch)
    from ui_components.background_tasks import MISSES_BEFORE_GIVING_UP, BackgroundTaskPanel

    feed = Feed()
    feed.processes = [_running("ghost", 50, 10)]
    panel = BackgroundTaskPanel(poll=feed)
    try:
        panel.track("ghost")
        feed.fail = True
        panel.refresh()  # must not raise nor lose the row
        assert not panel.rows["ghost"].finished and panel.rows["ghost"].bar.value() == 50
        feed.fail = False
        feed.processes = []
        for _ in range(MISSES_BEFORE_GIVING_UP):
            panel.refresh()
        assert panel.rows["ghost"].finished and panel.rows["ghost"].percent.text() == "Terminato"
    finally:
        _close(panel, app)


def test_request_track_from_a_worker_thread_runs_on_the_gui_thread(monkeypatch):
    app = _app(monkeypatch)
    from PyQt6.QtCore import QThread

    from ui_components.background_tasks import BackgroundTaskPanel

    feed = Feed()
    feed.processes = [_running("bg", 1, 1)]
    seen = []
    panel = BackgroundTaskPanel(poll=lambda: (seen.append(QThread.currentThread()), feed())[1])
    try:
        worker = threading.Thread(target=panel.request_track, args=("bg",))
        worker.start()
        worker.join(WAIT)
        assert "bg" not in panel.rows  # queued, not applied from the worker thread
        app.processEvents()
        assert "bg" in panel.rows
        assert seen and all(t is panel.thread() for t in seen)
    finally:
        _close(panel, app)


def test_native_hud_exposes_the_widget_and_track_task_command(monkeypatch):
    app = _app(monkeypatch)

    hud = NativeJarvisHud(use_html_center=False, on_system_action=lambda _a: None)
    try:
        feed = Feed()
        feed.processes = [_running("hud-task", 40, 12)]
        hud.bg_tasks._poll = feed
        assert hud.bg_tasks.isHidden()
        assert hud.handle_command("track_task", project="hud-task") is True
        assert not hud.bg_tasks.isHidden() and hud.bg_tasks.rows["hud-task"].bar.value() == 40
        assert hud.handle_command("track_task") is not True
    finally:
        hud.stop_timers()
        hud.close()
        hud.deleteLater()
        app.processEvents()
