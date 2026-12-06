"""100% Opaque Stark Industries / Mark-LVIII Mechanical Robotics Laboratory IDE."""

from __future__ import annotations

import contextlib
import html
import math
import os
import re
import shlex
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QPointF, QProcess, QRect, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.file_decoder import convert_file, decode_file, format_size
from ui_components.lab_editor import IDE_TEMPLATES, CodeEditorWidget

_MAX_PROMPT_CHARS = 16_000
_MAX_IMPORT_FILES = 200
_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9._\-\[\]<>=!~,]+$")
_CODE_BLOCK_RE = re.compile(r"```([A-Za-z0-9_+\-]*)\s*\n(.*?)```", re.DOTALL)
_IGNORED_DIRS = frozenset({
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
})


class _SubmitPlainTextEdit(QPlainTextEdit):
    """Prompt box where Enter submits immediately and Shift+Enter inserts a newline."""

    def __init__(self, on_submit: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit

    def keyPressEvent(self, event) -> None:
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ):
            event.accept()
            if callable(self._on_submit):
                self._on_submit()
            return
        super().keyPressEvent(event)


class _PcbExplorerFrame(QFrame):
    """Solid armored Explorer bay overlaid with Stark copper-gold & Arc-cyan PCB traces."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PcbExplorerFrame")
        self.setStyleSheet(
            "QFrame#PcbExplorerFrame { background: #010d14; "
            "border: 1px solid #0d3347; border-radius: 2px; }"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            cyan_traces = (
                ((12, 42), (48, 42), (66, 60), (w - 18, 60)),
                ((16, int(h * 0.56)), (62, int(h * 0.56)), (82, int(h * 0.62)), (w - 22, int(h * 0.62))),
            )
            gold_traces = (
                ((w - 14, 108), (w - 58, 108), (w - 78, 128), (18, 128)),
                (
                    (w - 16, max(160, h - 78)),
                    (int(w * 0.52), max(160, h - 78)),
                    (int(w * 0.42), max(140, h - 54)),
                    (18, max(140, h - 54)),
                ),
            )
            for col, group in (
                (QColor(14, 165, 233, 38), cyan_traces),
                (QColor(245, 158, 11, 34), gold_traces),
            ):
                painter.setPen(QPen(col, 1.2))
                for pts in group:
                    for i in range(len(pts) - 1):
                        painter.drawLine(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
                    painter.setBrush(col)
                    painter.drawEllipse(QPointF(*pts[-1]), 2.6, 2.6)
        finally:
            painter.end()


class LabArcReactorWidget(QWidget):
    """Animated Mark-85 Dual-Ring Arc Reactor: Stark Titanium-Gold armor + Arc Cyan core."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self._manually_stopped = False
        self.setFixedSize(58, 58)
        self.setToolTip("Reattore Arc MK-85 // Nucleo J.A.R.V.I.S.")
        self._timer = QTimer(self)
        self._timer.setInterval(75)
        self._timer.timeout.connect(self._tick)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._timer.start()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._phase = (self._phase + 0.03) % 1.0
        self.update()

    def stop_timer(self) -> None:
        self._manually_stopped = True
        self._timer.stop()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            not self._manually_stopped
            and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen"
            and not self._timer.isActive()
        ):
            self._timer.start()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            cx, cy = self.width() * 0.5, self.height() * 0.5
            r = min(cx, cy) - 3.0

            painter.setPen(QPen(QColor("#475569"), 2.6))
            painter.setBrush(QColor("#0B0F17"))
            painter.drawEllipse(QPointF(cx, cy), r, r)

            painter.save()
            painter.translate(cx, cy)
            painter.rotate(self._phase * 360.0)
            painter.setPen(QPen(QColor("#F59E0B"), 2.4))
            for deg in (0, 90, 180, 270):
                painter.drawArc(
                    int(-(r - 5)),
                    int(-(r - 5)),
                    int((r - 5) * 2),
                    int((r - 5) * 2),
                    deg * 16,
                    56 * 16,
                )
            painter.restore()

            painter.save()
            painter.translate(cx, cy)
            painter.rotate(-self._phase * 360.0)
            painter.setPen(QPen(QColor("#00E5FF"), 1.6))
            for i in range(8):
                ang = (i / 8.0) * math.tau
                x0, y0 = math.cos(ang) * (r - 13.0), math.sin(ang) * (r - 13.0)
                x1, y1 = math.cos(ang) * (r - 9.0), math.sin(ang) * (r - 9.0)
                painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            painter.restore()

            core_glow = QRadialGradient(cx, cy, 12.0)
            core_glow.setColorAt(0.0, QColor("#E0F7FA"))
            core_glow.setColorAt(0.55, QColor("#00E5FF"))
            core_glow.setColorAt(1.0, QColor(14, 165, 233, 40))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(core_glow)
            painter.drawEllipse(QPointF(cx, cy), 11.5, 11.5)
            painter.setPen(QPen(QColor("#F59E0B"), 1.2))
            painter.setBrush(QColor("#00E5FF"))
            painter.drawEllipse(QPointF(cx, cy), 6.2, 6.2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(cx, cy), 2.8, 2.8)
        finally:
            painter.end()


class JarvisLabIdeWidget(QWidget):
    """100% Opaque Mark-LVIII Programming IDE: live editor, Jedi, Runner, Pytest, Ruff, Pip & AI."""

    def __init__(
        self,
        *,
        on_send_text: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_send_text = on_send_text
        self._files: list[Path] = []
        self._roots: list[Path] = []
        self._decoded_by_path: dict[str, dict] = {}
        self._tab_by_path: dict[str, QWidget] = {}
        self._project_dir: Path | None = None
        self._proc: QProcess | None = None
        self._proc_label = ""
        self._last_run_exit: int | None = None
        self._last_run_output = ""
        self._last_assistant_reply = ""
        self._bg_cache: QPixmap | None = None
        self._bg_cache_key: tuple[int, int] | None = None

        self.setObjectName("JarvisLabIdeWidget")
        self.setAcceptDrops(True)
        self.setStyleSheet(
            "QWidget#JarvisLabIdeWidget { background: #00060a; color: #8ffcff; } "
            "QSplitter::handle { background: #0d3347; width: 2px; height: 2px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(6)

        btn_qss = (
            "QPushButton { background: #010d14; color: #8ffcff; "
            "border: 1px solid #1a5c7a; border-radius: 2px; "
            "padding: 3px 8px; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { background: #021d2b; color: #d8f8ff; border-color: #00d4ff; } "
            "QPushButton:disabled { color: #365768; border-color: #0d3347; }"
        )

        main_split = QSplitter(Qt.Orientation.Horizontal, self)
        main_split.setHandleWidth(3)

        # Mark-LVIII Deck Engineering Bay
        monitor_bezel = QFrame()
        monitor_bezel.setObjectName("CurvedMonitorBezel")
        monitor_bezel.setStyleSheet(
            "QFrame#CurvedMonitorBezel { background: #010d14; "
            "border: 1px solid #1a5c7a; border-top: 2px solid #00d4ff; border-radius: 2px; }"
        )
        monitor_outer = QVBoxLayout(monitor_bezel)
        monitor_outer.setContentsMargins(8, 6, 8, 8)
        monitor_outer.setSpacing(6)

        mon_hdr = QHBoxLayout()
        mon_hdr.setContentsMargins(2, 0, 2, 0)
        mon_hdr.setSpacing(10)
        core_badge = QLabel("04 · LABORATORIO IDE // MARK LVIII")
        core_badge.setStyleSheet(
            "color: #00d4ff; background: #00060a; border: 1px solid #1a5c7a; "
            "border-radius: 2px; padding: 2px 8px; font-family: 'Consolas', monospace; "
            "font-size: 10px; font-weight: bold; letter-spacing: 0.08em;"
        )
        mon_hdr.addWidget(core_badge)
        mon_hdr.addStretch(1)
        self._hdr_metrics_lbl = QLabel("FILE: 000 · DIM: 0 B · FORMATO: PRONTO")
        self._hdr_metrics_lbl.setStyleSheet(
            "color: #ffb547; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.06em; border: 0; background: transparent;"
        )
        mon_hdr.addWidget(self._hdr_metrics_lbl)
        monitor_outer.addLayout(mon_hdr)

        mon_split = QSplitter(Qt.Orientation.Horizontal, monitor_bezel)
        mon_split.setHandleWidth(2)

        # Left PCB-Textured Explorer
        left_frame = _PcbExplorerFrame()
        left_lay = QVBoxLayout(left_frame)
        left_lay.setContentsMargins(8, 8, 8, 8)
        left_lay.setSpacing(6)

        exp_hdr = QHBoxLayout()
        exp_hdr.setSpacing(4)
        exp_title = QLabel("EXPLORER // PCB")
        exp_title.setStyleSheet(
            "color: #00E5FF; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.1em; border: 0; background: transparent;"
        )
        exp_hdr.addWidget(exp_title)
        exp_hdr.addStretch(1)

        self._new_file_btn = QPushButton("+ Nuovo")
        self._new_file_btn.setToolTip("Crea un nuovo file dal template selezionato (Ctrl+N)")
        self._new_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_file_btn.setStyleSheet(btn_qss)
        self._new_file_btn.clicked.connect(lambda: self.create_new_file(template=self._template_combo.currentText()))
        exp_hdr.addWidget(self._new_file_btn)

        self._import_btn = QPushButton("+ File")
        self._import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_btn.setStyleSheet(btn_qss)
        self._import_btn.clicked.connect(self._browse_files)
        exp_hdr.addWidget(self._import_btn)

        self._folder_btn = QPushButton("+ Cartella")
        self._folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._folder_btn.setStyleSheet(btn_qss)
        self._folder_btn.clicked.connect(self._browse_folder)
        exp_hdr.addWidget(self._folder_btn)

        self._clear_btn = QPushButton("Pulisci")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setStyleSheet(btn_qss)
        self._clear_btn.clicked.connect(self.clear_files)
        exp_hdr.addWidget(self._clear_btn)
        left_lay.addLayout(exp_hdr)

        tmpl_row = QHBoxLayout()
        tmpl_row.setSpacing(4)
        self._template_combo = QComboBox()
        self._template_combo.addItems(list(IDE_TEMPLATES.keys()))
        self._template_combo.setStyleSheet(
            "QComboBox { background: #00060a; color: #8ffcff; border: 1px solid #0d3347; "
            "border-radius: 2px; padding: 2px 6px; font-family: Consolas, monospace; font-size: 9px; } "
            "QComboBox QAbstractItemView { background: #010d14; color: #8ffcff; selection-background-color: #0d3347; }"
        )
        tmpl_row.addWidget(self._template_combo, stretch=1)
        left_lay.addLayout(tmpl_row)

        self._tree_filter = QLineEdit()
        self._tree_filter.setPlaceholderText("Filtra file...")
        self._tree_filter.setClearButtonEnabled(True)
        self._tree_filter.setStyleSheet(
            "QLineEdit { background: #00060a; color: #d8f8ff; border: 1px solid #0d3347; "
            "border-radius: 2px; padding: 3px 6px; font-family: Consolas, monospace; font-size: 9.5px; }"
        )
        self._tree_filter.textChanged.connect(lambda _t: self._rebuild_tree())
        left_lay.addWidget(self._tree_filter)

        self._drop_banner = QLabel("Trascina qui file o cartelle\n(sorgenti modificabili, binari & documenti)")
        self._drop_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_banner.setWordWrap(True)
        self._drop_banner.setStyleSheet(
            "color: #94A3B8; background: #00060a; "
            "border: 1px dashed #1a5c7a; border-radius: 2px; "
            "padding: 5px; font-family: 'Consolas', monospace; font-size: 9px;"
        )
        left_lay.addWidget(self._drop_banner)

        self._file_tree = QTreeWidget()
        self._file_tree.setHeaderHidden(True)
        self._file_tree.setStyleSheet(
            "QTreeWidget { background: transparent; color: #F1F5F9; border: 0; "
            "font-family: 'Consolas', monospace; font-size: 10px; } "
            "QTreeWidget::item { padding: 3px 4px; } "
            "QTreeWidget::item:selected { background: #0d3347; color: #ffb547; }"
        )
        self._file_tree.itemClicked.connect(self._on_tree_item_clicked)
        left_lay.addWidget(self._file_tree, stretch=1)
        mon_split.addWidget(left_frame)

        # Center Solid Armored Code & Execution Bay
        center_frame = QFrame()
        center_frame.setStyleSheet(
            "QFrame { background: #00060a; border: 1px solid #0d3347; border-radius: 2px; }"
        )
        center_lay = QVBoxLayout(center_frame)
        center_lay.setContentsMargins(8, 6, 8, 6)
        center_lay.setSpacing(5)

        conv_bar = QHBoxLayout()
        conv_bar.setContentsMargins(2, 0, 2, 0)
        conv_bar.setSpacing(5)
        self._lang_badge = QLabel("PRONTO")
        self._lang_badge.setStyleSheet(
            "color: #00E5FF; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; border: 1px solid #0EA5E9; "
            "border-radius: 2px; padding: 2px 7px; background: #010d14;"
        )
        conv_bar.addWidget(self._lang_badge)
        conv_bar.addStretch(1)

        conv_lbl = QLabel("CONVERTI:")
        conv_lbl.setStyleSheet(
            "color: #F59E0B; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        conv_bar.addWidget(conv_lbl)
        for fmt in ("md", "txt", "json", "html"):
            cbtn = QPushButton(f"→ .{fmt}")
            cbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            cbtn.setStyleSheet(btn_qss)
            cbtn.clicked.connect(lambda _c=False, f=fmt: self.convert_active_file(f))
            conv_bar.addWidget(cbtn)
        center_lay.addLayout(conv_bar)

        # Engineering Toolbar: Save, Run, Test, Lint, Stop, Find, Pip
        code_bar = QHBoxLayout()
        code_bar.setContentsMargins(2, 0, 2, 0)
        code_bar.setSpacing(4)
        self._save_btn = QPushButton("💾 Salva")
        self._save_btn.setToolTip("Salva file attivo (Ctrl+S)")
        self._save_btn.clicked.connect(lambda: self.save_active_file())

        self._run_btn = QPushButton("▶ Esegui")
        self._run_btn.setToolTip("Esegui script attivo (F5)")
        self._run_btn.clicked.connect(lambda: self.run_active_file())

        self._test_btn = QPushButton("✓ Test")
        self._test_btn.setToolTip("Esegui pytest sul progetto (Ctrl+Shift+T)")
        self._test_btn.clicked.connect(lambda: self.run_tests())

        self._lint_btn = QPushButton("⚡ Lint")
        self._lint_btn.setToolTip("Controlla qualità con ruff")
        self._lint_btn.clicked.connect(lambda: self.lint_active_file())

        self._stop_btn = QPushButton("■ Stop")
        self._stop_btn.setToolTip("Termina processo in esecuzione")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.stop_process)

        self._find_btn = QPushButton("🔍 Trova")
        self._find_btn.setToolTip("Trova e sostituisci (Ctrl+F)")
        self._find_btn.clicked.connect(self.toggle_find_bar)

        self._pip_btn = QPushButton("📦 Pip")
        self._pip_btn.setToolTip("Elenca pacchetti installati nel .venv")
        self._pip_btn.clicked.connect(lambda: self.list_packages())

        for b in (
            self._save_btn,
            self._run_btn,
            self._test_btn,
            self._lint_btn,
            self._stop_btn,
            self._find_btn,
            self._pip_btn,
        ):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(btn_qss)
            code_bar.addWidget(b)
        code_bar.addStretch(1)
        center_lay.addLayout(code_bar)

        # Collapsible Find & Replace Bar
        self._find_bar = QFrame()
        self._find_bar.setStyleSheet(
            "QFrame { background: #010d14; border: 1px solid #1a5c7a; border-radius: 2px; }"
        )
        find_lay = QHBoxLayout(self._find_bar)
        find_lay.setContentsMargins(6, 4, 6, 4)
        find_lay.setSpacing(4)
        inp_qss = (
            "QLineEdit { background: #00060a; color: #d8f8ff; border: 1px solid #0d3347; "
            "border-radius: 2px; padding: 2px 6px; font-family: Consolas, monospace; font-size: 9.5px; }"
        )
        self._find_input = QLineEdit()
        self._find_input.setPlaceholderText("Cerca...")
        self._find_input.setStyleSheet(inp_qss)
        self._find_input.returnPressed.connect(lambda: self.find_in_active(forward=True))
        find_lay.addWidget(self._find_input, stretch=1)

        self._replace_input = QLineEdit()
        self._replace_input.setPlaceholderText("Sostituisci con...")
        self._replace_input.setStyleSheet(inp_qss)
        find_lay.addWidget(self._replace_input, stretch=1)

        for label, cb in (
            ("↓", lambda: self.find_in_active(forward=True)),
            ("↑", lambda: self.find_in_active(forward=False)),
            ("Sost.", self.replace_in_active),
            ("Tutti", self.replace_all_in_active),
            ("✕", lambda: self._find_bar.hide()),
        ):
            fb = QPushButton(label)
            fb.setStyleSheet(btn_qss)
            fb.clicked.connect(cb)
            find_lay.addWidget(fb)
        self._find_bar.hide()
        center_lay.addWidget(self._find_bar)

        code_split = QSplitter(Qt.Orientation.Vertical, center_frame)
        code_split.setHandleWidth(3)

        self._editor_tabs = QTabWidget()
        self._editor_tabs.setTabsClosable(True)
        self._editor_tabs.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #0d3347; background: #00060a; } "
            "QTabBar::tab { background: #010d14; color: #4a8fa3; "
            "border: 1px solid #0d3347; border-bottom: 0; "
            "padding: 5px 10px; font-family: 'Consolas', monospace; font-size: 10px; margin-right: 2px; } "
            "QTabBar::tab:selected { background: #02131d; color: #00d4ff; border-color: #00d4ff; font-weight: bold; }"
        )
        self._editor_tabs.currentChanged.connect(self._on_tab_changed)
        self._editor_tabs.tabCloseRequested.connect(self._close_editor_tab)
        code_split.addWidget(self._editor_tabs)
        self._add_welcome_tab()

        # Terminal / Runner Output Bay
        term_frame = QFrame()
        term_frame.setStyleSheet(
            "QFrame { background: #010d14; border: 1px solid #0d3347; border-radius: 2px; }"
        )
        term_lay = QVBoxLayout(term_frame)
        term_lay.setContentsMargins(6, 4, 6, 4)
        term_lay.setSpacing(4)
        term_hdr = QHBoxLayout()
        term_hdr.setSpacing(6)
        term_lbl = QLabel("TERMINALE // OUTPUT")
        term_lbl.setStyleSheet(
            "color: #00d4ff; font-family: Consolas, monospace; font-size: 9px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        term_hdr.addWidget(term_lbl)
        term_hdr.addStretch(1)
        term_clear = QPushButton("Pulisci Output")
        term_clear.setStyleSheet(btn_qss)
        term_clear.clicked.connect(lambda: self._terminal_output.clear())
        term_hdr.addWidget(term_clear)
        term_lay.addLayout(term_hdr)

        self._terminal_output = QPlainTextEdit()
        self._terminal_output.setReadOnly(True)
        self._terminal_output.setFont(QFont("Consolas", 9))
        self._terminal_output.setPlaceholderText("Output esecuzione script, pytest, ruff e pip...")
        self._terminal_output.setStyleSheet(
            "QPlainTextEdit { background: #00060a; color: #8ffcff; border: 1px solid #0d3347; "
            "padding: 4px 6px; font-family: Consolas, monospace; font-size: 9.5px; }"
        )
        term_lay.addWidget(self._terminal_output, stretch=1)

        self._terminal_input = QLineEdit()
        self._terminal_input.setPlaceholderText(
            "Comando terminale o /pip install <pacchetto> (premi Invio)..."
        )
        self._terminal_input.setStyleSheet(inp_qss)
        self._terminal_input.returnPressed.connect(self._submit_terminal_input)
        term_lay.addWidget(self._terminal_input)
        code_split.addWidget(term_frame)
        code_split.setSizes([420, 145])
        center_lay.addWidget(code_split, stretch=1)

        self._editor_status_lbl = QLabel("Ln 1, Col 1 · UTF-8 · PRONTO · Ctrl+Spazio autocomplete")
        self._editor_status_lbl.setStyleSheet(
            "color: #4a8fa3; font-family: Consolas, monospace; font-size: 9px; "
            "border: 0; background: transparent; padding: 1px 2px;"
        )
        center_lay.addWidget(self._editor_status_lbl)

        mon_split.addWidget(center_frame)
        mon_split.setSizes([245, 575])
        monitor_outer.addWidget(mon_split, stretch=1)
        main_split.addWidget(monitor_bezel)

        # Right Solid Armored Engineering Assistant Bay
        right_frame = QFrame()
        right_frame.setObjectName("LabSidebarAssistant")
        right_frame.setStyleSheet(
            "QFrame#LabSidebarAssistant { background: #010d14; "
            "border: 1px solid #1a5c7a; border-top: 2px solid #00d4ff; border-radius: 2px; }"
        )
        right_lay = QVBoxLayout(right_frame)
        right_lay.setContentsMargins(10, 8, 10, 8)
        right_lay.setSpacing(6)

        ai_hdr = QLabel("08 · IDE COMMUNICATIONS & CONSOLE")
        ai_hdr.setStyleSheet(
            "color: #d8f8ff; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.1em; border: 0; background: transparent;"
        )
        right_lay.addWidget(ai_hdr)

        self._status_lbl = QLabel("0 file pronti per J.A.R.V.I.S. · 0 B")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(
            "color: #00d4ff; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "border: 0; background: transparent;"
        )
        right_lay.addWidget(self._status_lbl)

        self._console_view = QTextBrowser()
        self._console_view.setReadOnly(True)
        self._console_view.setFixedHeight(74)
        self._console_view.setStyleSheet(
            "QTextBrowser { background: #00060a; color: #ffb547; "
            "border: 1px solid #0d3347; border-left: 3px solid #ffb547; border-radius: 2px; "
            "padding: 4px 6px; font-family: 'Consolas', monospace; font-size: 9.5px; }"
        )
        self.append_console_log("SYS: Stark Engineering Bay online · Editor & Runner pronti.")
        right_lay.addWidget(self._console_view)

        qa_row = QHBoxLayout()
        qa_row.setSpacing(4)
        self._analyze_btn = QPushButton("⚡ Analizza")
        self._summarize_btn = QPushButton("☰ Riassumi")
        self._bugs_btn = QPushButton("⌖ Bug")
        for btn, cmd in (
            (self._analyze_btn, "/analizza"),
            (self._summarize_btn, "/riassumi"),
            (self._bugs_btn, "/bug"),
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_qss)
            btn.clicked.connect(lambda _c=False, c=cmd: self.send_to_jarvis(c))
            qa_row.addWidget(btn)
        right_lay.addLayout(qa_row)

        self._chat_view = QTextBrowser()
        self._chat_view.setOpenExternalLinks(True)
        self._chat_view.setReadOnly(True)
        self._chat_view.setPlaceholderText("Chat dedicata al Laboratorio IDE…")
        self._chat_view.setStyleSheet(
            "QTextBrowser { background: #00060a; color: #d8f8ff; "
            "border: 1px solid #0d3347; border-radius: 2px; "
            "padding: 6px; font-family: 'Consolas', monospace; font-size: 11px; }"
        )
        right_lay.addWidget(self._chat_view, stretch=1)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        self.arc_reactor = LabArcReactorWidget(self)
        bottom_row.addWidget(self.arc_reactor, alignment=Qt.AlignmentFlag.AlignBottom)

        input_col = QVBoxLayout()
        input_col.setSpacing(3)
        slash_hint = QLabel("Invio = spedisci · /run /test /lint /save /pip /applica /convert /albero")
        slash_hint.setWordWrap(True)
        slash_hint.setStyleSheet(
            "color: #94A3B8; font-family: 'Consolas', monospace; font-size: 8px; "
            "border: 0; background: transparent;"
        )
        input_col.addWidget(slash_hint)

        composer_row = QHBoxLayout()
        composer_row.setSpacing(4)
        self._prompt_input = _SubmitPlainTextEdit(self._send_custom_prompt)
        self._prompt_input.setFixedHeight(58)
        self._prompt_input.setPlaceholderText("Scrivi a J.A.R.V.I.S. (premi Invio)…")
        self._prompt_input.setStyleSheet(
            "QPlainTextEdit { background: #00060a; color: #d8f8ff; "
            "border: 1px solid #1a5c7a; border-radius: 2px; "
            "padding: 6px; font-family: 'Consolas', monospace; font-size: 11px; }"
        )
        composer_row.addWidget(self._prompt_input, stretch=1)

        self._send_btn = QPushButton("➤")
        self._send_btn.setToolTip("Invia a J.A.R.V.I.S. (o premi Invio)")
        self._send_btn.setFixedSize(34, 58)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #02131d; color: #00d4ff; "
            "border: 1px solid #00d4ff; border-radius: 2px; "
            "font-family: 'Consolas', monospace; font-size: 13px; font-weight: bold; } "
            "QPushButton:hover { background: #00d4ff; color: #00060a; }"
        )
        self._send_btn.clicked.connect(self._send_custom_prompt)
        composer_row.addWidget(self._send_btn)
        input_col.addLayout(composer_row)
        bottom_row.addLayout(input_col, stretch=1)
        right_lay.addLayout(bottom_row)

        main_split.addWidget(right_frame)
        main_split.setSizes([780, 340])
        root.addWidget(main_split, stretch=1)

        # IDE Keyboard Shortcuts scoped to this widget tree
        self._setup_shortcuts()

    def _setup_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        bindings: list[tuple[str | Qt.Key, Callable[[], None]]] = [
            ("Ctrl+S", lambda: self.save_active_file()),
            (Qt.Key.Key_F5, lambda: self.run_active_file()),
            ("Ctrl+Shift+T", lambda: self.run_tests()),
            ("Ctrl+F", self.toggle_find_bar),
            ("Ctrl+N", lambda: self.create_new_file(template=self._template_combo.currentText())),
        ]
        self._shortcuts: list[QShortcut] = []
        for key, fn in bindings:
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(ctx)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

    def _ensure_bg_cache(self, iw: int, ih: int) -> QPixmap:
        key = (iw, ih)
        if self._bg_cache is not None and self._bg_cache_key == key:
            return self._bg_cache
        pm = QPixmap(iw, ih)
        pm.fill(QColor("#00060a"))
        painter = QPainter(pm)
        if painter.isActive():
            try:
                painter.setPen(QPen(QColor(0, 212, 255, 18), 1.0))
                for gx in range(0, iw, 40):
                    painter.drawLine(gx, 0, gx, ih)
                for gy in range(0, ih, 40):
                    painter.drawLine(0, gy, iw, gy)
                blen = 18
                painter.setPen(QPen(QColor("#00d4ff"), 1.8))
                for cx_b, cy_b, dx, dy in (
                    (4, 4, 1, 1),
                    (iw - 4, 4, -1, 1),
                    (4, ih - 4, 1, -1),
                    (iw - 4, ih - 4, -1, -1),
                ):
                    painter.drawLine(cx_b, cy_b, cx_b + dx * blen, cy_b)
                    painter.drawLine(cx_b, cy_b, cx_b, cy_b + dy * blen)
            finally:
                painter.end()
        self._bg_cache = pm
        self._bg_cache_key = key
        return pm

    def paintEvent(self, event) -> None:
        iw, ih = max(1, self.width()), max(1, self.height())
        bg = self._ensure_bg_cache(iw, ih)
        painter = QPainter(self)
        if painter.isActive():
            try:
                dirty = (
                    event.rect()
                    if event is not None and not event.rect().isNull()
                    else QRect(0, 0, iw, ih)
                )
                painter.drawPixmap(dirty, bg, dirty)
            finally:
                painter.end()
        super().paintEvent(event)

    def stop_timers(self) -> None:
        self.stop_process()
        if hasattr(self, "arc_reactor"):
            self.arc_reactor.stop_timer()

    def _add_welcome_tab(self) -> None:
        self._welcome_widget = QPlainTextEdit()
        self._welcome_widget.setReadOnly(True)
        self._welcome_widget.setFont(QFont("Consolas", 10))
        self._welcome_widget.setStyleSheet(
            "QPlainTextEdit { background: #00060a; color: #8ffcff; border: 0; padding: 12px; }"
        )
        self._welcome_widget.setPlainText(
            "LABORATORIO IDE // MARK LVIII ENGINEERING BAY\n"
            "==============================================\n\n"
            "• Clicca '+ Nuovo' (Ctrl+N) per creare file Python, Test Pytest, PyQt6, HTML/JS o JSON.\n"
            "• Trascina file singoli, multipli o intere cartelle con sottocartelle.\n"
            "• Editor live: numeri di riga, evidenziatore sintattico, indentazione smart, Ctrl+Spazio.\n"
            "• Toolbar esecuzione: 💾 Salva (Ctrl+S), ▶ Esegui (F5), ✓ Test (Ctrl+Shift+T), ⚡ Lint, 📦 Pip.\n"
            "• I file binari (PDF, DOCX, XLSX, PPTX, ZIP, SQLite, Immagini, EXE/BIN) restano decodificati.\n"
            "• Comandi rapidi in chat: /run, /test, /lint, /save, /pip list, /applica, /convert md, /albero.\n"
        )
        self._editor_tabs.addTab(self._welcome_widget, "Benvenuto")

    def dragEnterEvent(self, event) -> None:
        mime = event.mimeData()
        if mime is not None and mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            event.ignore()
            return
        paths = [
            Path(u.toLocalFile())
            for u in mime.urls()
            if u.isLocalFile() and u.toLocalFile() and Path(u.toLocalFile()).exists()
        ]
        if paths:
            self.import_files(paths)
            event.acceptProposedAction()
            return
        event.ignore()

    def _collect_paths(self, entries: list[str | Path]) -> list[Path]:
        collected: list[Path] = []
        for raw in entries:
            try:
                p = Path(raw).expanduser().resolve()
            except OSError:
                continue
            if p.is_file():
                collected.append(p)
            elif p.is_dir():
                if p not in self._roots:
                    self._roots.append(p)
                if self._project_dir is None:
                    self._project_dir = p
                for root_dir, dirnames, filenames in os.walk(p):
                    dirnames[:] = sorted(
                        d for d in dirnames if d.casefold() not in _IGNORED_DIRS
                    )
                    for fname in sorted(filenames):
                        collected.append((Path(root_dir) / fname).resolve())
                        if len(collected) >= _MAX_IMPORT_FILES:
                            return collected
        return collected

    def _default_project_dir(self) -> Path:
        if self._roots:
            return self._roots[0]
        if self._project_dir is not None and self._project_dir.exists():
            return self._project_dir
        key = self._active_file_key()
        if key:
            return Path(key).parent
        if self._files:
            return self._files[0].parent
        fallback = Path(__file__).resolve().parent.parent / "memory" / "lab_projects"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    def create_new_file(
        self,
        name: str | None = None,
        template: str = "Python Script",
        *,
        directory: Path | None = None,
        content: str | None = None,
    ) -> Path:
        """Create a new source file on disk from template/content and open it in the editor."""
        base_name, tmpl_body = IDE_TEMPLATES.get(template, IDE_TEMPLATES["File Vuoto"])
        target_name = str(name or base_name).strip() or base_name
        target_dir = (directory or self._default_project_dir()).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        dest = target_dir / target_name
        if name is None and dest.exists():
            stem, suffix = dest.stem, dest.suffix
            idx = 1
            while (target_dir / f"{stem}_{idx}{suffix}").exists():
                idx += 1
            dest = target_dir / f"{stem}_{idx}{suffix}"

        body = tmpl_body if content is None else str(content)
        dest.write_text(body, encoding="utf-8")
        self._project_dir = target_dir
        self.import_files([dest])
        widget = self._tab_by_path.get(str(dest.resolve()))
        if widget is not None:
            self._editor_tabs.setCurrentWidget(widget)
            if isinstance(widget, CodeEditorWidget):
                widget.setFocus()
        self.append_console_log(f"SYS: Creato file {dest.name}.")
        return dest

    def save_active_file(self) -> Path | None:
        """Persist active CodeEditorWidget buffer to disk and clear its dirty marker."""
        key = self._active_file_key()
        if not key:
            self._status_lbl.setText("Nessun file aperto da salvare.")
            return None
        widget = self._tab_by_path.get(key)
        if not isinstance(widget, CodeEditorWidget):
            self._status_lbl.setText("Il tab attivo è in sola lettura (file binario).")
            return None
        path = Path(key)
        path.write_text(widget.toPlainText(), encoding="utf-8")
        widget.mark_saved()
        self._decoded_by_path[key] = decode_file(path)
        self._refresh_tab_title(widget, dirty=False)
        self._refresh_status()
        self._update_editor_status()
        self.append_console_log(f"SYS: Salvato {path.name}.")
        return path

    def _save_all_dirty_editors(self) -> int:
        saved = 0
        for key, widget in list(self._tab_by_path.items()):
            if isinstance(widget, CodeEditorWidget) and widget.is_dirty():
                p = Path(key)
                p.write_text(widget.toPlainText(), encoding="utf-8")
                widget.mark_saved()
                self._decoded_by_path[key] = decode_file(p)
                self._refresh_tab_title(widget, dirty=False)
                saved += 1
        if saved:
            self._refresh_status()
            self._update_editor_status()
        return saved

    def import_files(self, paths: list[str | Path]) -> list[Path]:
        """Import files and/or folders recursively into the IDE tree and open editor tabs."""
        expanded = self._collect_paths(paths)
        added: list[Path] = []
        first_widget: QWidget | None = None
        existing_keys = {str(p.resolve()) for p in self._files}

        for p in expanded:
            if not p.is_file():
                continue
            key = str(p)
            if key in existing_keys:
                w = self._tab_by_path.get(key)
                if w is not None and first_widget is None:
                    first_widget = w
                continue

            existing_keys.add(key)
            self._files.append(p)
            added.append(p)
            w = self._create_file_tab(p)
            if first_widget is None:
                first_widget = w

        if self._files and self._welcome_widget is not None:
            idx = self._editor_tabs.indexOf(self._welcome_widget)
            if idx != -1:
                self._editor_tabs.removeTab(idx)
                self._welcome_widget.deleteLater()
                self._welcome_widget = None

        self._rebuild_tree()
        if first_widget is not None:
            self._editor_tabs.setCurrentWidget(first_widget)
        self._refresh_status()
        self._update_active_badge()
        self._update_editor_status()
        if added:
            self.append_console_log(f"SYS: Importati {len(added)} file nel Laboratorio IDE.")
        return added

    def _rebuild_tree(self) -> None:
        self._file_tree.clear()
        folder_nodes: dict[Path, QTreeWidgetItem] = {}
        query = self._tree_filter.text().strip().casefold() if hasattr(self, "_tree_filter") else ""

        def ensure_dir_node(dir_path: Path, root_anchor: Path | None) -> QTreeWidgetItem | None:
            if root_anchor is None:
                return None
            if dir_path in folder_nodes:
                return folder_nodes[dir_path]
            if dir_path == root_anchor:
                item = QTreeWidgetItem([f"📁 {dir_path.name}"])
                item.setToolTip(0, str(dir_path))
                self._file_tree.addTopLevelItem(item)
                item.setExpanded(True)
                folder_nodes[dir_path] = item
                return item
            parent_node = ensure_dir_node(dir_path.parent, root_anchor)
            item = QTreeWidgetItem([f"📁 {dir_path.name}"])
            item.setToolTip(0, str(dir_path))
            if parent_node is not None:
                parent_node.addChild(item)
                parent_node.setExpanded(True)
            else:
                self._file_tree.addTopLevelItem(item)
            folder_nodes[dir_path] = item
            return item

        for p in self._files:
            if query and query not in p.name.casefold() and query not in str(p).casefold():
                continue
            anchor = next((r for r in self._roots if p.is_relative_to(r)), None)
            size_txt = format_size(self._decoded_by_path.get(str(p), {}).get("size_bytes", 0))
            node = QTreeWidgetItem([f"📄 {p.name} ({size_txt})"])
            node.setData(0, Qt.ItemDataRole.UserRole, str(p))
            node.setToolTip(0, str(p))
            if anchor is not None:
                parent_dir = ensure_dir_node(p.parent, anchor)
                if parent_dir is not None:
                    parent_dir.addChild(node)
                    continue
            self._file_tree.addTopLevelItem(node)

    def _create_file_tab(self, path: Path) -> QWidget:
        key = str(path.resolve())
        existing = self._tab_by_path.get(key)
        if existing is not None:
            return existing

        decoded = decode_file(path)
        self._decoded_by_path[key] = decoded

        if not decoded["is_binary"]:
            editor = CodeEditorWidget(language=decoded["language"], file_path=path)
            editor.set_text_initial(decoded["text"])
            editor.cursor_position_changed.connect(lambda _ln, _col, w=editor: self._on_editor_cursor(w))
            editor.dirty_changed.connect(lambda dirty, w=editor: self._refresh_tab_title(w, dirty=dirty))
            view: QWidget = editor
        else:
            plain = QPlainTextEdit()
            plain.setReadOnly(True)
            plain.setFont(QFont("Consolas", 10))
            plain.setStyleSheet(
                "QPlainTextEdit { background: #00060a; color: #F1F5F9; border: 0; padding: 8px; } "
                "QScrollBar:vertical { background: #010d14; width: 5px; } "
                "QScrollBar::handle:vertical { background: #1a5c7a; border-radius: 2px; }"
            )
            plain.setPlainText(decoded["text"])
            view = plain

        view.setProperty("jarvis_file_path", key)
        self._tab_by_path[key] = view
        self._editor_tabs.addTab(view, path.name)
        return view

    def _refresh_tab_title(self, widget: QWidget, *, dirty: bool) -> None:
        idx = self._editor_tabs.indexOf(widget)
        if idx == -1:
            return
        key = str(widget.property("jarvis_file_path") or "")
        base = Path(key).name if key else self._editor_tabs.tabText(idx).lstrip("● ")
        self._editor_tabs.setTabText(idx, f"● {base}" if dirty else base)
        if self._editor_tabs.currentWidget() is widget:
            self._update_editor_status()

    def _on_editor_cursor(self, widget: CodeEditorWidget) -> None:
        if self._editor_tabs.currentWidget() is widget:
            self._update_editor_status()

    def _update_editor_status(self) -> None:
        if not hasattr(self, "_editor_status_lbl"):
            return
        current = self._editor_tabs.currentWidget()
        key = self._active_file_key()
        info = self._decoded_by_path.get(key or "")
        lang = info.get("language", "PRONTO") if info else "PRONTO"
        if isinstance(current, CodeEditorWidget):
            cur = current.textCursor()
            ln, col = cur.blockNumber() + 1, cur.columnNumber() + 1
            state = "Modificato" if current.is_dirty() else "Salvato"
            self._editor_status_lbl.setText(
                f"Ln {ln}, Col {col} · UTF-8 · {lang} · {state} · Ctrl+Spazio autocomplete"
            )
        else:
            self._editor_status_lbl.setText(f"Ln 1, Col 1 · Solo lettura · {lang}")

    def _on_tree_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        key = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        w = self._tab_by_path.get(key)
        if w is None:
            p = Path(key)
            if p.is_file():
                w = self._create_file_tab(p)
        if w is not None:
            self._editor_tabs.setCurrentWidget(w)

    def _on_tab_changed(self, _index: int) -> None:
        self._update_active_badge()
        self._update_editor_status()
        self._refresh_status()

    def _update_active_badge(self) -> None:
        if not hasattr(self, "_lang_badge"):
            return
        key = self._active_file_key()
        info = self._decoded_by_path.get(key or "")
        if info is None:
            self._lang_badge.setText("PRONTO")
            return
        self._lang_badge.setText(f"{info['kind']} · {info['language']}")

    def _active_file_key(self) -> str | None:
        current = self._editor_tabs.currentWidget()
        if current is None:
            return None
        val = str(current.property("jarvis_file_path") or "")
        return val or None

    def active_editor(self) -> CodeEditorWidget | None:
        """Return the active CodeEditorWidget if a text/source buffer is focused."""
        current = self._editor_tabs.currentWidget()
        return current if isinstance(current, CodeEditorWidget) else None

    def _close_editor_tab(self, index: int) -> None:
        w = self._editor_tabs.widget(index)
        if w is None or w is self._welcome_widget:
            return
        key = str(w.property("jarvis_file_path") or "")
        if key in self._tab_by_path:
            self._tab_by_path.pop(key, None)
        self._editor_tabs.removeTab(index)
        w.deleteLater()
        if self._editor_tabs.count() == 0:
            self._add_welcome_tab()
        self._update_active_badge()
        self._update_editor_status()

    def _browse_files(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(
            self,
            "Importa file nel Laboratorio IDE",
            str(Path.home()),
            "Tutti i file (*.*)",
        )
        if chosen:
            self.import_files(chosen)

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Importa cartella nel Laboratorio IDE",
            str(Path.home()),
        )
        if folder:
            self.import_files([folder])

    def _refresh_status(self) -> None:
        if not hasattr(self, "_status_lbl") or not hasattr(self, "_hdr_metrics_lbl"):
            return
        total_bytes = 0
        for p in self._files:
            with contextlib.suppress(OSError):
                total_bytes += p.stat().st_size
        n = len(self._files)
        sz = format_size(total_bytes)
        self._status_lbl.setText(f"{n} file pront{'o' if n == 1 else 'i'} per J.A.R.V.I.S. · {sz}")
        key = self._active_file_key()
        info = self._decoded_by_path.get(key or "")
        fmt = info.get("language", "PRONTO") if info else "PRONTO"
        self._hdr_metrics_lbl.setText(f"FILE: {n:03d} · DIM: {sz} · FORMATO: {fmt.upper()}")

    def imported_paths(self) -> list[Path]:
        return list(self._files)

    def clear_files(self) -> None:
        self._files.clear()
        self._roots.clear()
        self._decoded_by_path.clear()
        self._tab_by_path.clear()
        self._file_tree.clear()
        while self._editor_tabs.count() > 0:
            w = self._editor_tabs.widget(0)
            self._editor_tabs.removeTab(0)
            if w is not None:
                w.deleteLater()
        self._welcome_widget = None
        self._add_welcome_tab()
        self._refresh_status()
        self._update_active_badge()
        self._update_editor_status()

    # ── Find & Replace ──────────────────────────────────────────────────────

    def toggle_find_bar(self) -> None:
        show = not self._find_bar.isVisible()
        self._find_bar.setVisible(show)
        if show:
            ed = self.active_editor()
            if ed is not None:
                sel = ed.textCursor().selectedText()
                if sel and "\u2029" not in sel:
                    self._find_input.setText(sel)
            self._find_input.setFocus()
            self._find_input.selectAll()

    def find_in_active(self, *, forward: bool = True) -> bool:
        ed = self.active_editor()
        if ed is None:
            return False
        return ed.find_text(self._find_input.text(), forward=forward)

    def replace_in_active(self) -> bool:
        ed = self.active_editor()
        if ed is None:
            return False
        return ed.replace_current(self._find_input.text(), self._replace_input.text())

    def replace_all_in_active(self) -> int:
        ed = self.active_editor()
        if ed is None:
            return 0
        count = ed.replace_all(self._find_input.text(), self._replace_input.text())
        self.append_terminal_line(f"SYS: Sostituite {count} occorrenze.")
        return count

    # ── Async Process Runner (Python, Pytest, Ruff, Pip, Terminal) ─────────

    def _python_executable(self) -> str:
        root_dir = Path(__file__).resolve().parent.parent
        venv_py = root_dir / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (
            "python.exe" if os.name == "nt" else "python"
        )
        if venv_py.is_file():
            return str(venv_py)
        return sys.executable

    def append_terminal_line(self, text: str) -> None:
        self._terminal_output.appendPlainText(str(text))
        self._terminal_output.moveCursor(QTextCursor.MoveOperation.End)

    def stop_process(self) -> None:
        proc = self._proc
        if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
            proc.kill()
            proc.waitForFinished(1500)
            self.append_terminal_line("■ Processo terminato manualmente.")
        self._stop_btn.setEnabled(False)

    def _on_proc_output(self) -> None:
        if self._proc is None:
            return
        raw = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        if raw:
            self._last_run_output += raw
            self._terminal_output.moveCursor(QTextCursor.MoveOperation.End)
            self._terminal_output.insertPlainText(raw)
            self._terminal_output.moveCursor(QTextCursor.MoveOperation.End)

    def _on_proc_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        self._on_proc_output()
        self._last_run_exit = int(exit_code)
        self._stop_btn.setEnabled(False)
        badge = "OK" if exit_code == 0 else f"EXIT {exit_code}"
        self.append_terminal_line(f"─── [{self._proc_label}] completato ({badge}) ───")
        self.append_console_log(f"SYS: {self._proc_label} -> {badge}")

    def _start_process(
        self,
        program: str,
        args: list[str],
        cwd: Path,
        *,
        label: str,
        wait: bool = False,
    ) -> int | None:
        self.stop_process()
        self._last_run_exit = None
        self._last_run_output = ""
        self._proc_label = label

        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(cwd))
        proc.readyReadStandardOutput.connect(self._on_proc_output)
        proc.finished.connect(self._on_proc_finished)
        self._proc = proc

        self.append_terminal_line(f"$ {label}")
        self._stop_btn.setEnabled(True)
        proc.start(program, args)
        if not proc.waitForStarted(3000):
            err = proc.errorString()
            self._stop_btn.setEnabled(False)
            self.append_terminal_line(f"ERR: Avvio fallito: {err}")
            self._last_run_exit = 1
            return 1

        if wait:
            while proc.state() != QProcess.ProcessState.NotRunning:
                proc.waitForFinished(100)
                QCoreApplication.processEvents()
            self._on_proc_output()
            return self._last_run_exit
        return None

    def run_active_file(self, *, wait: bool = False) -> int | None:
        """Save if needed and execute the active script in the integrated terminal."""
        self.save_active_file()
        key = self._active_file_key()
        if not key:
            self.append_terminal_line("ERR: Apri prima un file da eseguire.")
            return None
        path = Path(key)
        ext = path.suffix.casefold()
        py = self._python_executable()

        if ext == ".py":
            return self._start_process(py, [str(path)], path.parent, label=f"python {path.name}", wait=wait)
        if ext in {".js", ".mjs"}:
            return self._start_process("node", [str(path)], path.parent, label=f"node {path.name}", wait=wait)
        if ext == ".ps1":
            return self._start_process(
                "pwsh", ["-NoProfile", "-File", str(path)], path.parent, label=f"pwsh {path.name}", wait=wait
            )
        if ext == ".json":
            return self._start_process(
                py, ["-m", "json.tool", str(path)], path.parent, label=f"json.tool {path.name}", wait=wait
            )
        self.append_terminal_line(f"INFO: Nessun runner automatico configurato per estensione '{ext}'.")
        return None

    def run_tests(self, *, wait: bool = False) -> int | None:
        """Save dirty editors and run pytest on the active test file or project root."""
        self._save_all_dirty_editors()
        key = self._active_file_key()
        if key:
            p = Path(key)
            target = p if p.name.startswith("test_") else p.parent
            cwd = p.parent
        else:
            cwd = self._default_project_dir()
            target = cwd
        py = self._python_executable()
        return self._start_process(
            py, ["-m", "pytest", str(target), "--tb=short"], cwd, label=f"pytest {target.name}", wait=wait
        )

    def lint_active_file(self, *, fix: bool = False, wait: bool = False) -> int | None:
        """Save active file and run ruff check (optionally with --fix)."""
        self.save_active_file()
        key = self._active_file_key()
        if not key:
            self.append_terminal_line("ERR: Apri prima un file da analizzare con ruff.")
            return None
        path = Path(key)
        py = self._python_executable()
        args = ["-m", "ruff", "check"]
        if fix:
            args.append("--fix")
        args.append(str(path))
        return self._start_process(py, args, path.parent, label=f"ruff {'fix' if fix else 'check'} {path.name}", wait=wait)

    def install_package(self, package: str, *, wait: bool = False) -> int | None:
        """Install a Python package cleanly inside the project's .venv."""
        clean_pkg = str(package or "").strip()
        if not clean_pkg or not _PKG_NAME_RE.match(clean_pkg):
            self.append_terminal_line(f"ERR: Nome pacchetto non valido: {clean_pkg!r}")
            return 1
        py = self._python_executable()
        cwd = self._default_project_dir()
        return self._start_process(
            py, ["-m", "pip", "install", clean_pkg], cwd, label=f"pip install {clean_pkg}", wait=wait
        )

    def list_packages(self, *, wait: bool = False) -> int | None:
        """List installed packages inside the project's .venv."""
        py = self._python_executable()
        cwd = self._default_project_dir()
        return self._start_process(py, ["-m", "pip", "list"], cwd, label="pip list (.venv)", wait=wait)

    def _submit_terminal_input(self) -> None:
        cmd = self._terminal_input.text().strip()
        self._terminal_input.clear()
        if cmd:
            self.run_terminal_command(cmd)

    def run_terminal_command(self, cmd: str, *, wait: bool = False) -> int | None:
        """Execute a terminal line command or /pip helper inside the project directory."""
        clean = str(cmd or "").strip()
        if not clean:
            return None
        low = clean.casefold()
        if low.startswith(("/pip ", "pip ")):
            parts = clean.split()
            if len(parts) >= 3 and parts[1].casefold() == "install":
                return self.install_package(parts[2], wait=wait)
            if len(parts) >= 2 and parts[1].casefold() == "list":
                return self.list_packages(wait=wait)
        cwd = self._default_project_dir()
        if os.name == "nt":
            return self._start_process("cmd.exe", ["/c", clean], cwd, label=clean, wait=wait)
        parts = shlex.split(clean)
        if not parts:
            return None
        return self._start_process(parts[0], parts[1:], cwd, label=clean, wait=wait)

    # ── AI Context, Apply Code, Convert & Slash Commands ────────────────────

    def apply_code_from_text(self, markdown_text: str) -> bool:
        """Extract the first fenced code block from AI output and insert/apply it to an editor."""
        m = _CODE_BLOCK_RE.search(str(markdown_text or ""))
        if not m:
            self.append_terminal_line("INFO: Nessun blocco ``` trovato nella risposta da applicare.")
            return False
        lang_hint = (m.group(1) or "").strip().casefold()
        code = m.group(2)
        ed = self.active_editor()
        if ed is not None:
            cur = ed.textCursor()
            cur.beginEditBlock()
            cur.select(QTextCursor.SelectionType.Document)
            cur.insertText(code)
            cur.endEditBlock()
            self.append_console_log("SYS: Codice applicato all'editor attivo (salva con Ctrl+S).")
            return True

        ext_map = {
            "python": ".py",
            "py": ".py",
            "javascript": ".js",
            "js": ".js",
            "html": ".html",
            "css": ".css",
            "json": ".json",
        }
        ext = ext_map.get(lang_hint, ".py")
        self.create_new_file(name=f"jarvis_generated{ext}", content=code)
        return True

    def convert_active_file(self, target_format: str = "md", output_dir: Path | None = None) -> Path | None:
        """Convert the currently active (or first imported) file into `.md`, `.txt`, `.json`, or `.html`."""
        key = self._active_file_key() or (str(self._files[0]) if self._files else None)
        if not key:
            self._status_lbl.setText("Importa prima almeno un file da convertire.")
            return None
        out_path = convert_file(Path(key), target_format, output_dir=output_dir)
        self.import_files([out_path])
        self._status_lbl.setText(f"Convertito in .{target_format.lstrip('.')}: {out_path.name}")
        self.append_console_log(f"SYS: Convertito -> {out_path.name}")
        return out_path

    def build_tree_summary(self) -> str:
        """Return an indented ASCII/Markdown tree of all imported files and folders."""
        if not self._files:
            return "Nessun file o cartella importata nel Laboratorio IDE."
        lines = [f"Albero Laboratorio IDE ({len(self._files)} file):"]
        for p in self._files:
            anchor = next((r for r in self._roots if p.is_relative_to(r)), None)
            rel = f"{anchor.name}/{p.relative_to(anchor).as_posix()}" if anchor is not None else p.name
            info = self._decoded_by_path.get(str(p), {})
            lines.append(f"- `{rel}` [{info.get('kind', 'File')} · {format_size(info.get('size_bytes', 0))}]")
        return "\n".join(lines)

    def _inspect_mcp_summary(self) -> str:
        plugins_dir = Path(__file__).resolve().parent.parent / "plugins"
        mcp_files = sorted(p.name for p in plugins_dir.glob("*mcp*.py")) if plugins_dir.exists() else []
        gev_ready = False
        try:
            from plugins import gev_plugin

            gev_ready = gev_plugin.is_starting_or_ready()
        except Exception:
            pass
        return (
            f"MCP attivi: transport core/mcp_transport.py · client: {', '.join(mcp_files) or 'nessuno'} · "
            f"GEV server attivo: {'sì' if gev_ready else 'standby'}"
        )

    def build_jarvis_prompt(self, instruction: str) -> str:
        clean_instr = str(instruction or "").strip() or "Analizza i file importati e descrivili in italiano."
        if not self._files:
            return clean_instr

        active_key = self._active_file_key() or ""
        ordered = sorted(
            self._files,
            key=lambda p: (0 if str(p.resolve()) == active_key else 1),
        )

        sections: list[str] = []
        budget = _MAX_PROMPT_CHARS
        for p in ordered:
            key = str(p.resolve())
            decoded = self._decoded_by_path.get(key) or decode_file(p)
            tab_w = self._tab_by_path.get(key)
            if isinstance(tab_w, CodeEditorWidget):
                body_full = tab_w.toPlainText()
            else:
                body_full = str(decoded.get("text") or "")
            header = (
                f"=== FILE: {p.name} ({p}) [{decoded.get('kind')} · {decoded.get('language')}] ===\n"
            )
            if budget <= len(header) + 64:
                sections.append(header + "[Contenuto omesso per limite lunghezza prompt]")
                continue
            take = min(len(body_full), budget - len(header))
            body = body_full[:take]
            if take < len(body_full):
                body += "\n...[troncato]"
            sections.append(header + body)
            budget -= len(header) + len(body) + 2

        return (
            f"{clean_instr}\n\n"
            f"Contesto decodificato dal Laboratorio IDE ({len(self._files)} file):\n\n"
            + "\n\n".join(sections)
        )

    def append_console_log(self, text: str) -> None:
        """Append diagnostic/status entry into the IDE top-right console with Stark amber/crimson styling."""
        clean = str(text or "").strip()
        if not clean:
            return
        ts = time.strftime("%H:%M:%S")
        upper = clean.upper()
        col = "#EF4444" if ("ERR" in upper or "BLOCCAT" in upper or "WARN" in upper) else "#F59E0B"
        esc = html.escape(clean)
        self._console_view.append(
            f"<span style='color:#64748B;'>[{ts}]</span> "
            f"<span style='color:{col};'>{esc}</span>"
        )
        self._console_view.moveCursor(QTextCursor.MoveOperation.End)

    def append_chat(self, role: str, text: str) -> None:
        """Append a formatted chat bubble exclusively inside the IDE Assistant view."""
        clean = str(text or "").strip()
        if not clean:
            return
        if role == "assistant":
            self._last_assistant_reply = clean
        ts = time.strftime("%H:%M")
        body = html.escape(clean).replace("\n", "<br>")
        if role == "user":
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#1A140B;"
                "border-right:3px solid #F59E0B;border-top:1px solid #451A03;"
                "border-left:1px solid #451A03;border-bottom:1px solid #451A03;'>"
                f"<span style='color:#F59E0B;font-family:Consolas,monospace;font-size:10.5px;'><b>[Tu]</b></span> "
                f"<span style='color:#F1F5F9;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#D97706;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        elif role == "system":
            is_err = "ERR" in clean.upper()
            col = "#EF4444" if is_err else "#F59E0B"
            block = (
                "<div style='margin:3px 0;padding:5px 8px;background:#1B0F12;"
                f"border-left:3px solid {col};border-top:1px solid {col};'>"
                f"<span style='color:{col};font-family:Consolas,monospace;font-size:10.5px;'><b>[Console]</b></span> "
                f"<span style='color:#F1F5F9;font-size:11px;'>{body}</span> "
                f"<span style='color:{col};font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        else:
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#111824;"
                "border-left:3px solid #00E5FF;border-top:1px solid #2E3B4E;"
                "border-right:1px solid #2E3B4E;border-bottom:1px solid #2E3B4E;'>"
                f"<span style='color:#00E5FF;font-family:Consolas,monospace;font-size:10.5px;'><b>[J.A.R.V.I.S.]</b></span> "
                f"<span style='color:#F1F5F9;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#94A3B8;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        self._chat_view.append(block)
        self._chat_view.moveCursor(QTextCursor.MoveOperation.End)
        self._chat_view.ensureCursorVisible()

    def clear_chat(self) -> None:
        """Clear messages inside the IDE chat view."""
        self._chat_view.clear()
        self._last_assistant_reply = ""

    def send_to_jarvis(self, instruction: str) -> str | None:
        raw = str(instruction or "").strip()
        low = raw.casefold()

        if low.startswith("/convert"):
            parts = low.split()
            fmt = parts[1] if len(parts) > 1 else "md"
            out = self.convert_active_file(fmt)
            if out is not None:
                self.append_chat("assistant", f"File convertito: {out}")
            return str(out) if out is not None else None
        if low in {"/albero", "/tree"}:
            summary = self.build_tree_summary()
            self._status_lbl.setText(f"Albero pronto ({len(self._files)} file)")
            self.append_chat("assistant", summary)
            return summary
        if low == "/mcp":
            info = self._inspect_mcp_summary()
            self._status_lbl.setText(info)
            self.append_chat("assistant", info)
            return info
        if low in {"/agenti", "/agents"}:
            info = (
                "Sub-agenti JARVIS: Writer, Browser, Vision, GEV, Watchdog, Symbiosis · "
                "Pipeline coding: supervisor_agent, research_agent, coder_agent, debugger_agent"
            )
            self._status_lbl.setText(info)
            self.append_chat("assistant", info)
            return info
        if low == "/save":
            p = self.save_active_file()
            return str(p) if p is not None else None
        if low == "/run":
            self.run_active_file()
            return "run"
        if low == "/test":
            self.run_tests()
            return "test"
        if low in {"/lint", "/format", "/fix"}:
            self.lint_active_file(fix=(low in {"/format", "/fix"}))
            return "lint"
        if low.startswith("/new"):
            _, _, arg_name = raw.partition(" ")
            created = self.create_new_file(
                name=arg_name.strip() or None,
                template=self._template_combo.currentText(),
            )
            return str(created)
        if low.startswith("/pip"):
            parts = raw.split()
            if len(parts) >= 3 and parts[1].casefold() == "install":
                self.install_package(parts[2])
                return f"pip install {parts[2]}"
            self.list_packages()
            return "pip list"
        if low.startswith("/applica"):
            _, _, arg = raw.partition(" ")
            source_text = arg.strip() or self._last_assistant_reply
            ok = self.apply_code_from_text(source_text)
            return "applied" if ok else None
        if low.startswith("/brain"):
            from core.multi_agent_brain import heuristic_plan

            _, _, arg_obj = raw.partition(" ")
            objective = arg_obj.strip() or "Analizza e migliora il progetto corrente"
            steps = heuristic_plan(objective, ("researcher", "analyst", "coder", "debugger"))
            lines = [f"Piano Cervello Multi-Agente ({len(steps)} step DAG):"]
            for st in steps:
                deps = f" <- {', '.join(st.depends_on)}" if st.depends_on else " (parallelo iniziale)"
                lines.append(f"- {st.id} [{st.role}]{deps}: {st.task}")
            summary = "\n".join(lines)
            self._status_lbl.setText(f"Brain DAG pronto ({len(steps)} step)")
            self.append_chat("assistant", summary)
            return summary

        expanded_map = {
            "/plan": "Crea un piano tecnico dettagliato passo-passo basato sui file importati.",
            "/analizza": "Analizza nel dettaglio i file importati: struttura, funzionamento, punti chiave ed eventuali criticità.",
            "/riassumi": "Riassumi in modo chiaro e schematico il contenuto dei file importati.",
            "/bug": "Spiega il codice o documento importato e segnala eventuali bug, errori o miglioramenti.",
        }
        cmd_tok, _, rest = raw.partition(" ")
        effective_instr = raw
        if cmd_tok.casefold() in expanded_map:
            effective_instr = expanded_map[cmd_tok.casefold()]
            if rest.strip():
                effective_instr = f"{effective_instr} Dettaglio utente: {rest.strip()}"

        is_slash_cmd = cmd_tok.casefold() in expanded_map
        if not self._files and is_slash_cmd:
            self._status_lbl.setText("Importa prima almeno un file (drag & drop, + File o + Cartella).")
            self.append_chat("system", "Importa prima almeno un file per eseguire questo comando sul codice.")
            return None

        prompt = self.build_jarvis_prompt(effective_instr) if self._files else effective_instr
        if callable(self._on_send_text):
            self._on_send_text(prompt)
        return prompt

    def _send_custom_prompt(self) -> None:
        text = self._prompt_input.toPlainText().strip()
        if not text:
            return
        self._prompt_input.clear()
        self.send_to_jarvis(text)
