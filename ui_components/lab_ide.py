"""Hybrid FUI + 3D Photorealistic Laboratory IDE: PCB Explorer, Curved Monitor Tabs & Amber Arc Assistant."""

from __future__ import annotations

import contextlib
import html
import math
import os
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient, QTextCursor
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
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

from core.file_decoder import convert_file, decode_file, format_size, highlight_code_html

_MAX_PROMPT_CHARS = 16_000
_MAX_IMPORT_FILES = 200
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
_WORKBENCH_ASSET = Path(__file__).resolve().parent / "assets" / "lab_ide_workbench_3d.png"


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
    """Left Explorer frame overlaid with subtle printed-circuit board (PCB) traces."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PcbExplorerFrame")
        self.setStyleSheet(
            "QFrame#PcbExplorerFrame { background: rgba(10, 17, 26, 224); "
            "border: 1px solid rgba(56, 189, 248, 85); border-radius: 6px; }"
        )

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            painter.setPen(QPen(QColor(56, 189, 248, 30), 1.1))
            traces = (
                ((12, 42), (48, 42), (66, 60), (w - 18, 60)),
                ((w - 14, 108), (w - 58, 108), (w - 78, 128), (18, 128)),
                ((16, int(h * 0.56)), (62, int(h * 0.56)), (82, int(h * 0.62)), (w - 22, int(h * 0.62))),
                ((w - 16, max(160, h - 78)), (int(w * 0.52), max(160, h - 78)), (int(w * 0.42), max(140, h - 54)), (18, max(140, h - 54))),
            )
            for pts in traces:
                for i in range(len(pts) - 1):
                    painter.drawLine(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
                painter.setBrush(QColor(56, 189, 248, 52))
                painter.drawEllipse(QPointF(*pts[-1]), 2.6, 2.6)
        finally:
            painter.end()


class LabArcReactorWidget(QWidget):
    """Animated circular Arc Reactor / HUD compass in warm amber (#F59E0B) + cyan core accent."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self.setFixedSize(56, 56)
        self.setToolTip("Nucleo Interazione J.A.R.V.I.S.")
        self._timer = QTimer(self)
        self._timer.setInterval(75)
        self._timer.timeout.connect(self._tick)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._timer.start()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.03) % 1.0
        self.update()

    def stop_timer(self) -> None:
        self._timer.stop()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            cx, cy = self.width() * 0.5, self.height() * 0.5
            r = min(cx, cy) - 4.0

            glow = QRadialGradient(cx, cy, r)
            glow.setColorAt(0.0, QColor(245, 158, 11, 145))
            glow.setColorAt(0.55, QColor(217, 119, 6, 55))
            glow.setColorAt(1.0, QColor(10, 17, 26, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(cx, cy), r, r)

            # Metallic bezel ring
            painter.setPen(QPen(QColor("#4A5868"), 2.0))
            painter.setBrush(QColor("#0A111A"))
            painter.drawEllipse(QPointF(cx, cy), r - 2.0, r - 2.0)

            # Rotating segmented amber Arc rings
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(self._phase * 360.0)
            painter.setPen(QPen(QColor("#F59E0B"), 2.2))
            for deg in (0, 90, 180, 270):
                painter.drawArc(int(-(r - 6)), int(-(r - 6)), int((r - 6) * 2), int((r - 6) * 2), deg * 16, 52 * 16)
            painter.restore()

            # Compass ticks
            for i in range(8):
                ang = (i / 8.0) * math.tau
                x0 = cx + math.cos(ang) * (r - 11.0)
                y0 = cy + math.sin(ang) * (r - 11.0)
                x1 = cx + math.cos(ang) * (r - 8.0)
                y1 = cy + math.sin(ang) * (r - 8.0)
                painter.setPen(QPen(QColor("#7DD3FC" if i % 2 == 0 else "#F59E0B"), 1.3))
                painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))

            # Glowing core
            painter.setPen(QPen(QColor("#FDE68A"), 1.6))
            painter.setBrush(QColor("#D97706"))
            painter.drawEllipse(QPointF(cx, cy), 8.5, 8.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#FEF3C7"))
            painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)
        finally:
            painter.end()


class JarvisLabIdeWidget(QWidget):
    """Hybrid FUI + 3D Workbench IDE: Header, Curved Monitor (PCB Tree + Code Tabs) & Glassmorphic Assistant."""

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
        self._bg_pixmap = QPixmap(str(_WORKBENCH_ASSET)) if _WORKBENCH_ASSET.is_file() else QPixmap()

        self.setObjectName("JarvisLabIdeWidget")
        self.setAcceptDrops(True)
        self.setStyleSheet(
            "QWidget#JarvisLabIdeWidget { background: #0A111A; color: #E2E8F0; } "
            "QSplitter::handle { background: rgba(56, 189, 248, 70); width: 2px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # ── Top Technical Header ─────────────────────────────────────────────
        top_bar = QFrame()
        top_bar.setStyleSheet(
            "QFrame { background: rgba(10, 17, 26, 220); "
            "border: 1px solid rgba(56, 189, 248, 85); border-radius: 6px; }"
        )
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(12, 6, 12, 6)
        top_lay.setSpacing(12)

        brand_lbl = QLabel("J.A.R.V.I.S. // ARTIFICIAL INTELLIGENCE")
        brand_lbl.setStyleSheet(
            "color: #38BDF8; font-family: 'Segoe UI', sans-serif; font-size: 11px; "
            "font-weight: 700; letter-spacing: 0.14em; border: 0; background: transparent;"
        )
        top_lay.addWidget(brand_lbl)

        core_badge = QLabel("LABORATORIO IDE // J.A.R.V.I.S.")
        core_badge.setStyleSheet(
            "color: #E2E8F0; background: #121C29; border: 1px solid #4A5868; "
            "border-radius: 4px; padding: 2px 8px; font-family: 'Consolas', monospace; "
            "font-size: 10px; font-weight: bold;"
        )
        top_lay.addWidget(core_badge)
        top_lay.addStretch(1)

        self._hdr_metrics_lbl = QLabel("FILE: 000 · DIM: 0 B · FORMATO: PRONTO")
        self._hdr_metrics_lbl.setStyleSheet(
            "color: #7DD3FC; font-family: 'Consolas', monospace; font-size: 10.5px; "
            "font-weight: bold; letter-spacing: 0.06em; border: 0; background: transparent;"
        )
        top_lay.addWidget(self._hdr_metrics_lbl)
        top_lay.addStretch(1)

        self._ide_clock_lbl = QLabel(time.strftime("%H:%M:%S"))
        self._ide_clock_lbl.setStyleSheet(
            "color: #F8FAFC; font-family: 'Consolas', monospace; font-size: 14px; "
            "font-weight: bold; letter-spacing: 0.1em; border: 0; background: transparent;"
        )
        top_lay.addWidget(self._ide_clock_lbl)
        root.addWidget(top_bar)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._clock_timer.start()

        btn_qss = (
            "QPushButton { background: rgba(18, 28, 41, 225); color: #7DD3FC; "
            "border: 1px solid rgba(56, 189, 248, 90); border-radius: 3px; "
            "padding: 3px 8px; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { background: #1E3A5F; color: #F8FAFC; border-color: #38BDF8; }"
        )

        # ── Main Horizontal Split: Curved Monitor (left+center) | Glassmorphic Sidebar (right) ──
        main_split = QSplitter(Qt.Orientation.Horizontal, self)
        main_split.setHandleWidth(3)

        # Curved Ultrawide Monitor Bezel Container
        monitor_bezel = QFrame()
        monitor_bezel.setObjectName("CurvedMonitorBezel")
        monitor_bezel.setStyleSheet(
            "QFrame#CurvedMonitorBezel { background: rgba(10, 17, 26, 222); "
            "border: 2px solid #4A5868; border-radius: 12px; }"
        )
        monitor_lay = QHBoxLayout(monitor_bezel)
        monitor_lay.setContentsMargins(8, 8, 8, 8)
        monitor_lay.setSpacing(6)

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
            "color: #38BDF8; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.1em; border: 0; background: transparent;"
        )
        exp_hdr.addWidget(exp_title)
        exp_hdr.addStretch(1)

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

        self._drop_banner = QLabel("Trascina qui file o cartelle\n(binari, sorgenti & documenti)")
        self._drop_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_banner.setWordWrap(True)
        self._drop_banner.setStyleSheet(
            "color: #7DD3FC; background: rgba(18, 28, 41, 185); "
            "border: 1px dashed rgba(56, 189, 248, 105); border-radius: 4px; "
            "padding: 6px; font-family: 'Consolas', monospace; font-size: 9px;"
        )
        left_lay.addWidget(self._drop_banner)

        self._file_tree = QTreeWidget()
        self._file_tree.setHeaderHidden(True)
        self._file_tree.setStyleSheet(
            "QTreeWidget { background: transparent; color: #E2E8F0; border: 0; "
            "font-family: 'Consolas', monospace; font-size: 10px; } "
            "QTreeWidget::item { padding: 3px 4px; } "
            "QTreeWidget::item:selected { background: rgba(56, 189, 248, 45); color: #F8FAFC; }"
        )
        self._file_tree.itemClicked.connect(self._on_tree_item_clicked)
        left_lay.addWidget(self._file_tree, stretch=1)
        mon_split.addWidget(left_frame)

        # Center Curved Editor Canvas
        center_frame = QFrame()
        center_frame.setStyleSheet(
            "QFrame { background: rgba(18, 28, 41, 214); "
            "border: 1px solid rgba(56, 189, 248, 85); border-radius: 6px; }"
        )
        center_lay = QVBoxLayout(center_frame)
        center_lay.setContentsMargins(8, 6, 8, 6)
        center_lay.setSpacing(6)

        conv_bar = QHBoxLayout()
        conv_bar.setContentsMargins(2, 0, 2, 0)
        conv_bar.setSpacing(5)
        self._lang_badge = QLabel("PRONTO")
        self._lang_badge.setStyleSheet(
            "color: #38BDF8; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; border: 1px solid rgba(56, 189, 248, 95); "
            "border-radius: 3px; padding: 2px 7px; background: #0A111A;"
        )
        conv_bar.addWidget(self._lang_badge)
        conv_bar.addStretch(1)

        conv_lbl = QLabel("CONVERTI:")
        conv_lbl.setStyleSheet(
            "color: #94A3B8; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        conv_bar.addWidget(conv_lbl)
        for fmt in ("md", "txt", "json", "html"):
            cbtn = QPushButton(f"→ .{fmt}")
            cbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            cbtn.setStyleSheet(btn_qss)
            cbtn.clicked.connect(lambda _c=False, f=fmt: self.convert_active_file(f))
            conv_bar.addWidget(cbtn)
        center_lay.addLayout(conv_bar)

        self._editor_tabs = QTabWidget()
        self._editor_tabs.setTabsClosable(True)
        self._editor_tabs.setStyleSheet(
            "QTabWidget::pane { border: 0; background: #0A111A; } "
            "QTabBar::tab { background: #121C29; color: #94A3B8; "
            "border: 1px solid #2C3744; border-bottom: 0; "
            "padding: 5px 10px; font-family: 'Consolas', monospace; font-size: 10px; margin-right: 2px; } "
            "QTabBar::tab:selected { background: #0A111A; color: #38BDF8; border-color: #38BDF8; font-weight: bold; }"
        )
        self._editor_tabs.currentChanged.connect(self._on_tab_changed)
        self._editor_tabs.tabCloseRequested.connect(self._close_editor_tab)
        center_lay.addWidget(self._editor_tabs, stretch=1)
        self._add_welcome_tab()
        mon_split.addWidget(center_frame)
        mon_split.setSizes([240, 560])
        monitor_lay.addWidget(mon_split)
        main_split.addWidget(monitor_bezel)

        # ── Right Glassmorphic Sidebar Assistant (Top Console+Chat | Bottom Arc+Input) ──
        right_frame = QFrame()
        right_frame.setObjectName("LabSidebarAssistant")
        right_frame.setStyleSheet(
            "QFrame#LabSidebarAssistant { background: rgba(10, 17, 26, 204); "
            "border: 1px solid rgba(56, 189, 248, 105); border-radius: 8px; }"
        )
        right_lay = QVBoxLayout(right_frame)
        right_lay.setContentsMargins(10, 8, 10, 8)
        right_lay.setSpacing(6)

        ai_hdr = QLabel("SIDEBAR ASSISTANT // LOG & CHAT IDE")
        ai_hdr.setStyleSheet(
            "color: #38BDF8; font-family: 'Segoe UI', sans-serif; font-size: 10px; "
            "font-weight: 700; letter-spacing: 0.1em; border: 0; background: transparent;"
        )
        right_lay.addWidget(ai_hdr)

        self._status_lbl = QLabel("0 file pronti per J.A.R.V.I.S. · 0 B")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(
            "color: #F59E0B; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "border: 0; background: transparent;"
        )
        right_lay.addWidget(self._status_lbl)

        # Top Section 1: Compact Diagnostic Console (Amber/Coral highlights)
        self._console_view = QTextBrowser()
        self._console_view.setReadOnly(True)
        self._console_view.setFixedHeight(74)
        self._console_view.setStyleSheet(
            "QTextBrowser { background: rgba(10, 17, 26, 225); color: #F59E0B; "
            "border: 1px solid rgba(245, 158, 11, 80); border-radius: 4px; "
            "padding: 4px 6px; font-family: 'Consolas', monospace; font-size: 9.5px; }"
        )
        self.append_console_log("SYS: Laboratorio IDE online · In attesa di input.")
        right_lay.addWidget(self._console_view)

        # Compact Quick-Action Toolbar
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

        # Top Section 2: Dedicated IDE Chat History (Isolated from Cockpit)
        self._chat_view = QTextBrowser()
        self._chat_view.setOpenExternalLinks(True)
        self._chat_view.setReadOnly(True)
        self._chat_view.setPlaceholderText("Chat dedicata al Laboratorio IDE…")
        self._chat_view.setStyleSheet(
            "QTextBrowser { background: rgba(18, 28, 41, 210); color: #E2E8F0; "
            "border: 1px solid rgba(56, 189, 248, 85); border-radius: 4px; "
            "padding: 6px; font-family: 'Segoe UI', sans-serif; font-size: 11px; }"
        )
        right_lay.addWidget(self._chat_view, stretch=1)

        # Bottom Section: Amber Arc Reactor + Instant Enter Input Box
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        self.arc_reactor = LabArcReactorWidget(self)
        bottom_row.addWidget(self.arc_reactor, alignment=Qt.AlignmentFlag.AlignBottom)

        input_col = QVBoxLayout()
        input_col.setSpacing(3)
        slash_hint = QLabel("Invio = spedisci · Shift+Invio = a capo · Comandi: /convert md /albero /mcp /agenti")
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
            "QPlainTextEdit { background: #0A111A; color: #F8FAFC; "
            "border: 1px solid rgba(245, 158, 11, 110); border-radius: 4px; "
            "padding: 6px; font-family: 'Segoe UI', sans-serif; font-size: 11px; }"
        )
        composer_row.addWidget(self._prompt_input, stretch=1)

        self._send_btn = QPushButton("▶")
        self._send_btn.setToolTip("Invia a J.A.R.V.I.S. (o premi Invio)")
        self._send_btn.setFixedSize(34, 58)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #121C29; color: #F59E0B; "
            "border: 1px solid #F59E0B; border-radius: 4px; "
            "font-family: 'Consolas', monospace; font-size: 13px; font-weight: bold; } "
            "QPushButton:hover { background: #F59E0B; color: #0A111A; }"
        )
        self._send_btn.clicked.connect(self._send_custom_prompt)
        composer_row.addWidget(self._send_btn)
        input_col.addLayout(composer_row)
        bottom_row.addLayout(input_col, stretch=1)
        right_lay.addLayout(bottom_row)

        main_split.addWidget(right_frame)
        main_split.setSizes([760, 340])
        root.addWidget(main_split, stretch=1)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            w, h = self.width(), self.height()
            painter.fillRect(0, 0, w, h, QColor("#0A111A"))
            if not self._bg_pixmap.isNull() and w > 0 and h > 0:
                scaled = self._bg_pixmap.scaled(
                    w,
                    h,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                sx = max(0, (scaled.width() - w) // 2)
                sy = max(0, (scaled.height() - h) // 2)
                painter.drawPixmap(0, 0, scaled, sx, sy, w, h)
                # Subtle translucent dark glaze keeping the 3D desk props visible while protecting contrast
                painter.fillRect(0, 0, w, h, QColor(10, 17, 26, 118))
        finally:
            painter.end()
        super().paintEvent(event)

    def _update_clock(self) -> None:
        self._ide_clock_lbl.setText(time.strftime("%H:%M:%S"))

    def stop_timers(self) -> None:
        self._clock_timer.stop()
        if hasattr(self, "arc_reactor"):
            self.arc_reactor.stop_timer()

    def _add_welcome_tab(self) -> None:
        self._welcome_widget = QPlainTextEdit()
        self._welcome_widget.setReadOnly(True)
        self._welcome_widget.setFont(QFont("Consolas", 10))
        self._welcome_widget.setStyleSheet(
            "QPlainTextEdit { background: #0A111A; color: #E2E8F0; border: 0; padding: 12px; }"
        )
        self._welcome_widget.setPlainText(
            "LABORATORIO IDE // J.A.R.V.I.S.\n"
            "================================\n\n"
            "• Trascina file singoli, multipli o intere cartelle con sottocartelle.\n"
            "• I file binari (PDF, DOCX, XLSX, PPTX, ZIP, SQLite, Immagini, EXE/BIN)\n"
            "  vengono decodificati automaticamente.\n"
            "• I sorgenti hanno evidenziazione della sintassi automatica.\n"
            "• Premi INVIO nella casella a destra per parlare subito con J.A.R.V.I.S.\n"
            "  (Shift+Invio per andare a capo) oppure usa /convert md, /albero, /mcp, /agenti.\n"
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
                for root_dir, dirnames, filenames in os.walk(p):
                    dirnames[:] = sorted(
                        d for d in dirnames if d.casefold() not in _IGNORED_DIRS
                    )
                    for fname in sorted(filenames):
                        collected.append((Path(root_dir) / fname).resolve())
                        if len(collected) >= _MAX_IMPORT_FILES:
                            return collected
        return collected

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
        if added:
            self.append_console_log(f"SYS: Importati {len(added)} file nel Laboratorio IDE.")
        return added

    def _rebuild_tree(self) -> None:
        self._file_tree.clear()
        folder_nodes: dict[Path, QTreeWidgetItem] = {}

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

        if not decoded["is_binary"] and decoded["language"] != "Text":
            view: QWidget = QTextBrowser()
            view.setOpenExternalLinks(False)
            view.setStyleSheet(
                "QTextBrowser { background: #0A111A; color: #E2E8F0; border: 0; } "
                "QScrollBar:vertical { background: transparent; width: 5px; } "
                "QScrollBar::handle:vertical { background: #2C3744; border-radius: 2px; }"
            )
            view.setHtml(highlight_code_html(decoded["text"], decoded["language"]))
        else:
            plain = QPlainTextEdit()
            plain.setReadOnly(True)
            plain.setFont(QFont("Consolas", 10))
            plain.setStyleSheet(
                "QPlainTextEdit { background: #0A111A; color: #E2E8F0; border: 0; padding: 8px; } "
                "QScrollBar:vertical { background: transparent; width: 5px; } "
                "QScrollBar::handle:vertical { background: #2C3744; border-radius: 2px; }"
            )
            plain.setPlainText(decoded["text"])
            view = plain

        view.setProperty("jarvis_file_path", key)
        self._tab_by_path[key] = view
        self._editor_tabs.addTab(view, path.name)
        return view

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

    def _update_active_badge(self) -> None:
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
            decoded = self._decoded_by_path.get(str(p.resolve())) or decode_file(p)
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
        """Append diagnostic/status entry into the IDE top-right console with amber/coral styling."""
        clean = str(text or "").strip()
        if not clean:
            return
        ts = time.strftime("%H:%M:%S")
        upper = clean.upper()
        col = "#FB7185" if ("ERR" in upper or "BLOCCAT" in upper or "WARN" in upper) else "#F59E0B"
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
        ts = time.strftime("%H:%M")
        body = html.escape(clean).replace("\n", "<br>")
        if role == "user":
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#1A140A;"
                "border-right:3px solid #F59E0B;border-top:1px solid #451A03;"
                "border-left:1px solid #451A03;border-bottom:1px solid #451A03;'>"
                f"<span style='color:#F59E0B;font-family:Consolas,monospace;font-size:10.5px;'><b>[Tu]</b></span> "
                f"<span style='color:#F8FAFC;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#D97706;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        elif role == "system":
            is_err = "ERR" in clean.upper()
            col = "#FB7185" if is_err else "#F59E0B"
            block = (
                "<div style='margin:3px 0;padding:5px 8px;background:#1A1008;"
                f"border-left:3px solid {col};border-top:1px solid {col};'>"
                f"<span style='color:{col};font-family:Consolas,monospace;font-size:10.5px;'><b>[Console]</b></span> "
                f"<span style='color:#F8FAFC;font-size:11px;'>{body}</span> "
                f"<span style='color:{col};font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        else:
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#0A1826;"
                "border-left:3px solid #38BDF8;border-top:1px solid #1E3A5F;"
                "border-right:1px solid #1E3A5F;border-bottom:1px solid #1E3A5F;'>"
                f"<span style='color:#7DD3FC;font-family:Consolas,monospace;font-size:10.5px;'><b>[J.A.R.V.I.S.]</b></span> "
                f"<span style='color:#E2E8F0;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#38BDF8;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        self._chat_view.append(block)
        self._chat_view.moveCursor(QTextCursor.MoveOperation.End)
        self._chat_view.ensureCursorVisible()

    def clear_chat(self) -> None:
        """Clear messages inside the IDE chat view."""
        self._chat_view.clear()

    def send_to_jarvis(self, instruction: str) -> str | None:
        raw = str(instruction or "").strip()
        low = raw.casefold()

        # Local instant slash commands (conversion, tree, MCP/sub-agent inspection)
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

        # AI-assisted slash command expansion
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
