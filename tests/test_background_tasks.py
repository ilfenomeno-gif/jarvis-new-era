from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

from ui_components.native_hud import (
    NativeJarvisHud,  # imports QtWebEngine before any QApplication exists
)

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


def _close(tracker, app):
    tracker.stop_timers()
    tracker.clear()
    tracker.deleteLater()
    app.processEvents()


def test_format_elapsed():
    from ui_components.background_tasks import format_elapsed

    assert format_elapsed(0) == "00:00"
    assert format_elapsed(90.7) == "01:30"
    assert format_elapsed(4503) == "75:03"
    assert format_elapsed(None) == "--:--"


def test_widget_tracks_progress_then_shows_completed_with_report_link(monkeypatch, tmp_path):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskTracker

    report = tmp_path / "r.md"
    report.write_text("# r", encoding="utf-8")
    opened = []
    feed = Feed()
    feed.processes = [_running("demo", 33.3, 90)]
    panel = BackgroundTaskTracker(poll=feed, opener=opened.append)
    try:
        panel.track("demo")
        row = panel.rows["demo"]
        assert panel._timer.isActive()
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
    from ui_components.background_tasks import BackgroundTaskTracker

    secret = tmp_path / "x.exe"
    secret.write_text("x", encoding="utf-8")
    opened = []
    feed = Feed()
    feed.recent = [{"project_name": "bad", "status": "failed", "elapsed_time": 5, "report": str(secret)}]
    panel = BackgroundTaskTracker(poll=feed, opener=opened.append)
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
    from ui_components.background_tasks import BackgroundTaskTracker

    feed = Feed()
    feed.processes = [_running("a", 10, 5), _running("b", 20, 6)]
    panel = BackgroundTaskTracker(poll=feed)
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
    from ui_components.background_tasks import MISSES_BEFORE_GIVING_UP, BackgroundTaskTracker

    feed = Feed()
    feed.processes = [_running("ghost", 50, 10)]
    panel = BackgroundTaskTracker(poll=feed)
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

    from ui_components.background_tasks import BackgroundTaskTracker

    feed = Feed()
    feed.processes = [_running("bg", 1, 1)]
    seen = []
    panel = BackgroundTaskTracker(poll=lambda: (seen.append(QThread.currentThread()), feed())[1])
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


def _hud(monkeypatch):
    app = _app(monkeypatch)
    hud = NativeJarvisHud(use_html_center=False, on_system_action=lambda _a: None)
    return app, hud


def _close_hud(hud, app):
    hud.stop_timers()
    hud.close()
    hud.deleteLater()
    app.processEvents()


def test_track_task_command_puts_the_progress_row_inside_a_new_jarvis_message(monkeypatch):
    app, hud = _hud(monkeypatch)
    try:
        feed = Feed()
        feed.processes = [_running("hud-task", 40, 12)]
        hud.bg_tasks._poll = feed
        assert not hasattr(hud, "_bg_panel") and hud.bg_tasks.rows == {}
        before = len(hud._chat_view.messages)
        assert hud.handle_command("track_task", project="hud-task") is True
        assert len(hud._chat_view.messages) == before + 1
        message = hud._chat_view.messages[-1]
        row = hud.bg_tasks.rows["hud-task"]
        assert message.role == "assistant" and "hud-task" in message.plain_text()
        assert row.bar.value() == 40 and row in message.inline_widgets and message.isAncestorOf(row)
        assert hud.handle_command("track_task") is not True
    finally:
        _close_hud(hud, app)


def test_run_swarm_start_inserts_the_bar_in_the_chat_layout_and_it_turns_green(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from plugins import run_swarm, subagents
    from ui_components.mark58_deck import M58

    app, hud = _hud(monkeypatch)
    started = []

    class FakeSupervisor:
        roles = {"researcher": None, "implementer": None, "reviewer": None}

        def __init__(self, memory=None):
            pass

    monkeypatch.setattr(subagents, "Supervisor", FakeSupervisor)
    monkeypatch.setattr(subagents, "_default_memory", lambda: None)
    monkeypatch.setattr(run_swarm, "_worker", lambda *a, **k: started.append(a[2]))
    report = tmp_path / "report.md"
    report.write_text("# r", encoding="utf-8")
    player = SimpleNamespace(track_background_task=lambda p: hud.handle_command("track_task", project=p))
    try:
        feed = Feed()
        feed.processes = [_running("inline-swarm", 40, 12)]
        hud.bg_tasks._poll = feed
        out = json.loads(run_swarm.run({"goal": "g", "project_name": "inline-swarm"}, player=player))
        assert out["ok"] is True
        subagents._RUNS["inline-swarm"][1].join(WAIT)

        chat = hud._chat_view
        message = chat.messages[-1]
        row = hud.bg_tasks.rows["inline-swarm"]
        assert chat._lay.indexOf(message) >= 0 and chat._content.isAncestorOf(message)  # inline in the chat layout
        assert message._inline.indexOf(row) >= 0 and row.bar.value() == 40

        hud.append_chat("assistant", "messaggio successivo")
        assert chat._lay.indexOf(chat.messages[-1]) > chat._lay.indexOf(message)  # the bar stays under ITS message

        feed.processes = []
        feed.recent = [{"project_name": "inline-swarm", "status": "completed", "elapsed_time": 9, "report": str(report)}]
        hud.bg_tasks.refresh()
        assert row.finished and row.percent.text() == "Completato" and M58.GREEN in row.bar.styleSheet()
        assert "Apri il report" in row.step.text() and message.isAncestorOf(row)
        assert not hud.bg_tasks._timer.isActive()

        hud.clear_chat()
        assert hud.bg_tasks.rows == {} and chat.messages == []
    finally:
        subagents._RUNS.pop("inline-swarm", None)
        run_swarm._STARTED.pop("inline-swarm", None)
        _close_hud(hud, app)


def test_chat_stream_scrolls_to_the_newest_message(monkeypatch):
    app = _app(monkeypatch)
    from ui_components.chat_stream import ChatStreamView

    chat = ChatStreamView()
    chat.resize(240, 120)
    chat.show()
    try:
        for i in range(30):
            chat.add_message("assistant", f"<div>messaggio {i}</div>")
        _wait_for(app, lambda: chat.verticalScrollBar().maximum() > 0)
        bar = chat.verticalScrollBar()
        _wait_for(app, lambda: bar.value() == bar.maximum())
        assert bar.maximum() > 0 and bar.value() == bar.maximum()
        bar.setValue(0)  # the user scrolled up...
        chat.add_message("assistant", "<div>nuovo</div>")  # ...a new message still brings the view down
        _wait_for(app, lambda: bar.value() == bar.maximum() and bar.value() > 0)
        assert bar.value() == bar.maximum() > 0
        assert "nuovo" in chat.toPlainText() and chat.toHtml()
        chat.clear()
        assert chat.messages == [] and chat.toPlainText().strip() == ""
    finally:
        chat.close()
        chat.deleteLater()
        app.processEvents()


def test_parallel_task_shows_one_bar_per_thread_and_a_combined_counter(monkeypatch, tmp_path):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskTracker

    def par(*statuses):
        return {"total": 3, "finished": sum(s in ("done", "failed") for s in statuses), "running": statuses.count("running"),
                "tasks": [{"index": i, "role": "researcher", "task": c, "status": s}
                          for i, (c, s) in enumerate(zip(("BTC", "ETH", "SOL"), statuses, strict=True), 1)]}

    final = tmp_path / "final_report.md"
    final.write_text("# f", encoding="utf-8")
    feed = Feed()
    feed.processes = [dict(_running("coins", 25, 10, "1/3 completati - in corso: researcher: ETH"),
                           parallel=par("done", "running", "running"))]
    panel = BackgroundTaskTracker(poll=feed)
    try:
        panel.track("coins")
        row = panel.rows["coins"]
        bars = row.threads._rows
        assert len(bars) == 3 and not row.threads.isHidden() and "1/3 completati" in row.step.text()
        assert [bars[i][1].value() for i in (1, 2, 3)] == [100, 50, 50]

        feed.processes = [dict(_running("coins", 75, 20, "researcher: sintesi"), parallel=par("done", "done", "failed"))]
        panel.refresh()
        assert [bars[i][1].value() for i in (1, 2, 3)] == [100, 100, 100] and "✗" in bars[3][0].text()

        feed.processes = []
        feed.recent = [{"project_name": "coins", "status": "completed", "elapsed_time": 30, "report": "r.md",
                        "final_report": str(final), "parallel": par("done", "done", "done")}]
        panel.refresh()
        assert row.finished and "Apri il report finale" in row.step.text() and row.report == str(final)
        assert all("✓" in bars[i][0].text() for i in (1, 2, 3))  # the per-thread bars stay in the finished message
    finally:
        _close(panel, app)


def _queued(name, label=None):
    return {"project_name": name, "name": label or name, "status": "queued", "progress_percentage": 0,
            "elapsed_time": 0.0, "current_step": "In attesa"}


def test_queue_view_shows_one_running_and_two_waiting_jobs_with_summary_and_cancel(monkeypatch):
    app = _app(monkeypatch)
    from ui_components.background_tasks import BackgroundTaskTracker
    from ui_components.mark58_deck import M58

    feed = Feed()
    feed.processes = [dict(_running("memory:index", 45, 75, "3/7 · Projects/a.md"), name="Indicizzazione memoria"),
                      _queued("plugin:meteo", "Plugin meteo"), _queued("swarm-x", "Swarm x")]
    cancelled = []
    panel = BackgroundTaskTracker(poll=feed, cancel_fn=cancelled.append)
    try:
        for name in ("memory:index", "plugin:meteo", "swarm-x"):
            panel.track(name)
        assert panel.summary_text == "In coda: 2 · In esecuzione: 1" and panel.summary.text() == panel.summary_text
        run, wait = panel.rows["memory:index"], panel.rows["plugin:meteo"]
        assert run.title.text() == "Indicizzazione memoria" and run.percent.text() == "45%"
        assert run.elapsed.text() == "01:15" and "3/7" in run.step.text() and run.bar.value() == 45
        assert wait.percent.text() == "In coda" and wait.bar.value() == 0 and M58.AMB in wait.percent.styleSheet()
        assert not any(r.cancel_btn.isHidden() for r in panel.rows.values())

        wait.cancel_btn.click()  # "Annulla" on a waiting job
        assert cancelled == ["plugin:meteo"] and not wait.cancel_btn.isEnabled()

        feed.processes = [_running("swarm-x", 10, 3)]
        feed.recent = [
            {"project_name": "memory:index", "status": "completed", "elapsed_time": 80, "report": ""},
            {"project_name": "plugin:meteo", "status": "cancelled", "elapsed_time": 0, "reason": "cancelled before it started"},
        ]
        panel.refresh()
        assert panel.summary_text == "In coda: 0 · In esecuzione: 1"
        assert run.finished and run.percent.text() == "Completato" and M58.GREEN in run.bar.styleSheet()
        assert wait.finished and wait.percent.text() == "Annullato" and wait.cancel_btn.isHidden()
        assert not panel.rows["swarm-x"].finished and not panel.rows["swarm-x"].cancel_btn.isHidden()

        feed.processes, feed.recent = [], [{"project_name": "swarm-x", "status": "failed", "elapsed_time": 9, "reason": "HTTP 401"}]
        panel.refresh()
        failed = panel.rows["swarm-x"]
        assert failed.percent.text() == "Fallito" and M58.MUTED in failed.bar.styleSheet() and "HTTP 401" in failed.step.text()
        assert panel.summary_text == "" and panel.summary.isHidden()
    finally:
        _close(panel, app)


def test_default_poll_reads_the_job_manager_and_links_the_output(monkeypatch, tmp_path):
    app = _app(monkeypatch)
    from core import task_queue
    from ui_components.background_tasks import BackgroundTaskTracker, default_poll

    gate = threading.Event()
    docs = tmp_path / "docs.md"
    docs.write_text("# d", encoding="utf-8")

    def blocked(label):
        task_queue.report_progress(40, f"{label} in corso")
        gate.wait(WAIT)
        task_queue.mark_job(output=str(docs))

    manager = task_queue.get_job_manager()
    first = manager.enqueue("Primo", blocked, "uno", key="job-a")
    second = manager.enqueue("Secondo", blocked, "due", key="job-b")
    third = manager.enqueue("Terzo", blocked, "tre", key="job-c")
    panel = BackgroundTaskTracker(poll=default_poll)
    try:
        _wait_for(app, lambda: first.current_step and second.current_step)
        data = default_poll()
        assert data["counts"] == {"pending": 1, "running": 2}
        states = {p["project_name"]: p["status"] for p in data["processes"]}
        assert states == {"job-a": "running", "job-b": "running", "job-c": "queued"}
        for key in ("job-a", "job-c"):
            panel.track(key)
        assert panel.summary_text == "In coda: 1 · In esecuzione: 2"
        assert panel.rows["job-c"].percent.text() == "In coda"

        panel.rows["job-c"].cancel_btn.click()  # real cancel through the manager
        assert third.status == task_queue.CANCELLED and panel.rows["job-c"].percent.text() == "Annullato"

        gate.set()
        assert first.wait(WAIT)
        panel.refresh()
        row = panel.rows["job-a"]
        assert row.finished and row.percent.text() == "Completato" and row.report == str(docs)
        assert "Apri il report" in row.step.text()
    finally:
        gate.set()
        _close(panel, app)
