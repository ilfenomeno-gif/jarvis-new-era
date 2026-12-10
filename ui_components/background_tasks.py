"""Live progress rows for background swarm tasks, shown inline inside the chat message that started them.

``BackgroundTaskTracker`` polls ``run_swarm`` (``action='status'``) from a ``QTimer`` that lives on the GUI thread,
so every widget update already happens on the Qt main thread. ``request_track`` is the only entry point meant for
other threads: it goes through a Qt signal, which Qt queues onto the GUI thread. For each tracked project the
tracker asks ``host_factory`` for the chat message that should carry the row (``ChatMessageWidget``).
"""

from __future__ import annotations

import contextlib
import html
import json
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui_components.mark58_deck import M58

POLL_INTERVAL_MS = 1000
MISSES_BEFORE_GIVING_UP = 3
OPEN_DELAY_MS = 200

_FINAL = {
    "completed": ("Completato", M58.GREEN),
    "failed": ("Fallito", M58.MUTED),
    "interrupted": ("Interrotto", M58.AMB),
}


def format_elapsed(seconds) -> str:
    """mm:ss (minutes keep counting past 59)."""
    try:
        total = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "--:--"
    return f"{total // 60:02d}:{total % 60:02d}"


def default_poll() -> dict:
    from plugins import run_swarm

    return json.loads(run_swarm.run({"action": "status", "include_recent": True}))


class _ThreadStrip(QWidget):
    """Swarm mode: one thin bar per parallel task (queued / running / done / failed), shown under the combined bar."""

    _LOOK = {
        "queued": ("·", M58.TEXT_DIM, 0),
        "running": ("▶", M58.PRI, 50),
        "done": ("✓", M58.GREEN, 100),
        "failed": ("✗", M58.MUTED, 100),
        "interrupted": ("■", M58.AMB, 100),
    }

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(2)
        self._lay = lay
        self._rows: dict[int, tuple[QLabel, QProgressBar]] = {}

    def set_tasks(self, tasks: list[dict]) -> None:
        for task in tasks:
            index = int(task.get("index") or 0)
            mark, color, value = self._LOOK.get(str(task.get("status")), self._LOOK["queued"])
            if index not in self._rows:
                line = QHBoxLayout()
                line.setSpacing(6)
                label = QLabel()
                label.setMinimumWidth(0)
                label.setStyleSheet(f"color: {M58.TEXT_DIM}; font-family: 'Consolas'; font-size: 9px;")
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setTextVisible(False)
                bar.setFixedSize(70, 4)
                line.addWidget(label, stretch=1)
                line.addWidget(bar)
                self._lay.addLayout(line)
                self._rows[index] = (label, bar)
            label, bar = self._rows[index]
            text = f"{mark} {task.get('role')}: {task.get('task')}"
            label.setText(html.escape(text))
            label.setToolTip(text)
            bar.setValue(value)
            bar.setStyleSheet(
                f"QProgressBar {{ background: {M58.PANEL2}; border: 0; border-radius: 2px; }} "
                f"QProgressBar::chunk {{ background: {color}; border-radius: 2px; }}"
            )
        self.setVisible(bool(self._rows))


class TaskRow(QFrame):
    """One background task: title + percentage, progress bar, elapsed time, current step / report link."""

    dismissed = pyqtSignal(str)

    def __init__(self, project: str, opener: Callable[[QUrl], object] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.project = project
        self.finished = False
        self.report = ""
        self._opener = opener or QDesktopServices.openUrl
        self.setStyleSheet(
            f"TaskRow {{ background: {M58.PANEL}; border: 1px solid {M58.BORDER}; border-radius: 3px; }} "
            "QLabel { border: 0; background: transparent; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.title = QLabel(project)
        self.title.setStyleSheet(f"color: {M58.WHITE}; font-family: 'Consolas'; font-size: 10px; font-weight: bold;")
        self.percent = QLabel("0%")
        self.percent.setStyleSheet(f"color: {M58.PRI}; font-family: 'Consolas'; font-size: 10px;")
        self.close_btn = QPushButton("×")
        self.close_btn.setFlat(True)
        self.close_btn.setFixedSize(14, 14)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet(f"QPushButton {{ color: {M58.TEXT_DIM}; border: 0; font-size: 12px; }}")
        self.close_btn.clicked.connect(lambda: self.dismissed.emit(self.project))
        self.close_btn.hide()
        head.addWidget(self.title, stretch=1)
        head.addWidget(self.percent)
        head.addWidget(self.close_btn)
        lay.addLayout(head)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)
        self._paint_bar(M58.PRI)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.elapsed = QLabel("00:00")
        self.elapsed.setStyleSheet(f"color: {M58.AMB}; font-family: 'Consolas'; font-size: 9.5px;")
        self.step = QLabel("In avvio…")
        self.step.setStyleSheet(f"color: {M58.TEXT_DIM}; font-family: 'Consolas'; font-size: 9.5px;")
        self.step.setMinimumWidth(0)
        self.step.setTextFormat(Qt.TextFormat.RichText)
        self.step.linkActivated.connect(self._open_report)
        foot.addWidget(self.elapsed)
        foot.addWidget(self.step, stretch=1)
        lay.addLayout(foot)
        self.threads = _ThreadStrip()
        self.threads.hide()
        lay.addWidget(self.threads)

    def _paint_bar(self, color: str) -> None:
        self.bar.setStyleSheet(
            f"QProgressBar {{ background: {M58.PANEL2}; border: 0; border-radius: 2px; }} "
            f"QProgressBar::chunk {{ background: {color}; border-radius: 2px; }}"
        )

    def _set_step(self, text: str) -> None:
        # The label clips long steps (minimum width 0); the tooltip keeps the full text.
        self.step.setText(html.escape(text))
        self.step.setToolTip(text)

    def update_running(self, info: dict) -> None:
        pct = max(0, min(100, int(round(float(info.get("progress_percentage") or 0)))))
        self.bar.setValue(pct)
        self.percent.setText(f"{pct}%")
        self.elapsed.setText(format_elapsed(info.get("elapsed_time")))
        self._set_step(str(info.get("current_step") or "In esecuzione…"))
        self._show_threads(info)

    def _show_threads(self, info: dict) -> None:
        parallel = info.get("parallel")
        if isinstance(parallel, dict) and parallel.get("tasks"):
            self.threads.set_tasks(parallel["tasks"])

    def finish(self, info: dict) -> None:
        """Freeze the row: final state, last elapsed time and a link to the report."""
        self.finished = True
        label, color = _FINAL.get(str(info.get("status")), ("Terminato", M58.TEXT_DIM))
        done = label == "Completato"
        self.bar.setValue(100 if done else max(self.bar.value(), 0))
        self._paint_bar(color)
        self.percent.setText(label)
        self._show_threads(info)
        self.percent.setStyleSheet(f"color: {color}; font-family: 'Consolas'; font-size: 10px; font-weight: bold;")
        if info.get("elapsed_time") is not None:
            self.elapsed.setText(format_elapsed(info.get("elapsed_time")))
        final = str(info.get("final_report") or "")
        self.report = final or str(info.get("report") or "")
        if self.report:
            href = html.escape(QUrl.fromLocalFile(self.report).toString(), quote=True)
            self.step.setText(f'<a style="color:{M58.PRI}" href="{href}">{"Apri il report finale" if final else "Apri il report"}</a>')
            self.step.setToolTip(self.report)
        else:
            self._set_step(str(info.get("reason") or "Nessun report disponibile"))
        self.close_btn.show()

    def _open_report(self, _href: str = "") -> None:
        path = Path(self.report)
        # Only the report file the backend recorded for this task is opened, never an arbitrary link.
        if self.report and path.suffix.lower() == ".md" and path.is_file():
            url = QUrl.fromLocalFile(str(path))
            # Return from the click handler first: launching the viewer must not coincide with a repaint or a spoken notice.
            QTimer.singleShot(OPEN_DELAY_MS, lambda: self._opener(url))


class BackgroundTaskTracker(QObject):
    """Owns the ``TaskRow`` of every tracked task and refreshes them from one timer while any is running."""

    track_requested = pyqtSignal(str)

    def __init__(
        self,
        poll: Callable[[], dict] | None = None,
        interval_ms: int = POLL_INTERVAL_MS,
        parent: QObject | None = None,
        opener: Callable[[QUrl], object] | None = None,
        host_factory: Callable[[str], object] | None = None,
    ):
        super().__init__(parent)
        self._poll = poll or default_poll
        self._opener = opener
        self._host_factory = host_factory
        self._rows: dict[str, TaskRow] = {}
        self._misses: dict[str, int] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh)
        # Emitted from a worker thread, this is delivered on the GUI thread (queued connection).
        self.track_requested.connect(self.track)

    @property
    def rows(self) -> dict[str, TaskRow]:
        return self._rows

    def request_track(self, project: str) -> None:
        """Thread-safe entry point."""
        self.track_requested.emit(str(project))

    def track(self, project: str) -> None:
        project = str(project or "").strip()
        if not project:
            return
        old = self._rows.get(project)
        if old is not None and not old.finished:
            return
        if old is not None:
            self._remove(project)
        row = TaskRow(project, opener=self._opener)
        row.dismissed.connect(self._remove)
        # The host is the chat message that carries the row; without one the row is simply not displayed.
        host = self._host_factory(project) if self._host_factory else None
        if host is not None:
            host.attach_widget(row)
        self._rows[project] = row
        self._misses[project] = 0
        self._timer.start()
        self.refresh()

    def _remove(self, project: str) -> None:
        row = self._rows.pop(project, None)
        self._misses.pop(project, None)
        if row is not None:
            row.hide()
            row.deleteLater()
        if not self._rows:
            self._timer.stop()

    def clear(self) -> None:
        """Forget every row (the chat that held them is being cleared)."""
        self._timer.stop()
        for row in self._rows.values():
            row.hide()
            row.deleteLater()
        self._rows.clear()
        self._misses.clear()

    def _apply(self, name: str, row: TaskRow, active: dict, recent: dict) -> None:
        if name in active:
            self._misses[name] = 0
            row.update_running(active[name])
        elif name in recent:
            row.finish(recent[name])
        else:
            self._misses[name] = self._misses.get(name, 0) + 1
            if self._misses[name] >= MISSES_BEFORE_GIVING_UP:
                row.finish({"status": "unknown"})

    def refresh(self) -> None:
        try:
            data = self._poll()
        except Exception:  # noqa: BLE001 - a failed poll keeps the last state, the next tick retries
            return
        if not isinstance(data, dict) or not data.get("ok", True):
            return
        active = {p.get("project_name"): p for p in data.get("processes") or []}
        recent = {p.get("project_name"): p for p in data.get("recent") or []}
        for name, row in list(self._rows.items()):
            if row.finished:
                continue
            # One repaint per row (bar, texts, stylesheet) instead of one per property: this is what runs when a
            # task ends, right before the spoken notification, so it has to be as cheap as possible.
            row.setUpdatesEnabled(False)
            try:
                self._apply(name, row, active, recent)
            except RuntimeError:  # the row's chat message was deleted underneath us
                self._rows.pop(name, None)
                self._misses.pop(name, None)
                continue
            finally:
                with contextlib.suppress(RuntimeError):
                    row.setUpdatesEnabled(True)
        if all(row.finished for row in self._rows.values()):
            self._timer.stop()

    def stop_timers(self) -> None:
        self._timer.stop()
