"""Antigravity-style 3-pane Laboratory IDE page for importing and analyzing multi-files with JARVIS."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_MAX_EDITOR_BYTES = 120 * 1024
_MAX_PROMPT_CHARS = 16_000


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _read_preview_text(path: Path, max_bytes: int = _MAX_EDITOR_BYTES) -> tuple[str, bool]:
    """Safely read text (or render hex metadata for binaries) without freezing the UI."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return f"[Errore lettura file: {exc}]", False

    total = len(raw)
    snippet = raw[:max_bytes]
    if b"\x00" in snippet:
        hex_head = " ".join(f"{b:02x}" for b in snippet[:64])
        return (
            f"[File binario · {path.name} · {_format_size(total)}]\n\n"
            f"Intestazione esadecimale (primi 64 byte):\n{hex_head}",
            True,
        )

    try:
        text = snippet.decode("utf-8")
    except UnicodeDecodeError:
        text = snippet.decode("latin-1", errors="replace")

    if total > max_bytes:
        text += f"\n\n... [Troncato per anteprima: mostrati {_format_size(max_bytes)} di {_format_size(total)}]"
    return text, False


class JarvisLabIdeWidget(QWidget):
    """3-pane IDE page: Explorer (left) | Multi-Tab Viewer (center) | JARVIS Assistant (right)."""

    def __init__(
        self,
        *,
        on_send_text: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_send_text = on_send_text
        self._files: list[Path] = []
        self._tab_by_path: dict[str, QWidget] = {}

        self.setObjectName("JarvisLabIdeWidget")
        self.setAcceptDrops(True)
        self.setStyleSheet(
            "QWidget#JarvisLabIdeWidget { background: #000000; color: #d8f6ff; } "
            "QSplitter::handle { background: rgba(0, 212, 255, 50); width: 2px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(2)

        # ── Left Pane: Explorer ─────────────────────────────────────────────
        left_frame = QFrame()
        left_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        left_lay = QVBoxLayout(left_frame)
        left_lay.setContentsMargins(8, 8, 8, 8)
        left_lay.setSpacing(6)

        exp_hdr = QHBoxLayout()
        exp_title = QLabel("EXPLORER · FILE IMPORTATI")
        exp_title.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.09em; border: 0; background: transparent;"
        )
        exp_hdr.addWidget(exp_title)
        exp_hdr.addStretch(1)

        btn_qss = (
            "QPushButton { background: #000000; color: #00e5ff; "
            "border: 1px solid rgba(0, 212, 255, 80); border-radius: 2px; "
            "padding: 2px 8px; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { background: #072235; color: #ffffff; border-color: #00e5ff; }"
        )
        self._import_btn = QPushButton("+ Importa")
        self._import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_btn.setStyleSheet(btn_qss)
        self._import_btn.clicked.connect(self._browse_files)
        exp_hdr.addWidget(self._import_btn)

        self._clear_btn = QPushButton("Pulisci")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setStyleSheet(btn_qss)
        self._clear_btn.clicked.connect(self.clear_files)
        exp_hdr.addWidget(self._clear_btn)
        left_lay.addLayout(exp_hdr)

        self._drop_banner = QLabel("Trascina qui uno o più file\noppure clicca + Importa")
        self._drop_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_banner.setWordWrap(True)
        self._drop_banner.setStyleSheet(
            "color: #6ea8c2; background: #030910; "
            "border: 1px dashed rgba(0, 212, 255, 85); border-radius: 2px; "
            "padding: 8px; font-family: 'Consolas', monospace; font-size: 9.5px;"
        )
        left_lay.addWidget(self._drop_banner)

        self._file_list = QListWidget()
        self._file_list.setStyleSheet(
            "QListWidget { background: #000000; color: #d8f6ff; border: 0; "
            "font-family: 'Consolas', monospace; font-size: 10.5px; } "
            "QListWidget::item { padding: 4px 6px; border-bottom: 1px solid rgba(0, 212, 255, 22); } "
            "QListWidget::item:selected { background: #082338; color: #00e5ff; }"
        )
        self._file_list.itemClicked.connect(self._on_file_item_clicked)
        left_lay.addWidget(self._file_list, stretch=1)
        splitter.addWidget(left_frame)

        # ── Center Pane: Multi-Tab Code/Text Viewer ─────────────────────────
        center_frame = QFrame()
        center_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        center_lay = QVBoxLayout(center_frame)
        center_lay.setContentsMargins(4, 4, 4, 4)
        center_lay.setSpacing(4)

        self._editor_tabs = QTabWidget()
        self._editor_tabs.setTabsClosable(True)
        self._editor_tabs.setStyleSheet(
            "QTabWidget::pane { border: 0; background: #000000; } "
            "QTabBar::tab { background: #030910; color: #6ea8c2; "
            "border: 1px solid rgba(0, 212, 255, 45); border-bottom: 0; "
            "padding: 5px 10px; font-family: 'Consolas', monospace; font-size: 10px; margin-right: 2px; } "
            "QTabBar::tab:selected { background: #071e30; color: #00e5ff; border-color: #00e5ff; font-weight: bold; }"
        )
        self._editor_tabs.tabCloseRequested.connect(self._close_editor_tab)
        center_lay.addWidget(self._editor_tabs, stretch=1)
        self._add_welcome_tab()
        splitter.addWidget(center_frame)

        # ── Right Pane: JARVIS File Assistant ───────────────────────────────
        right_frame = QFrame()
        right_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        right_lay = QVBoxLayout(right_frame)
        right_lay.setContentsMargins(10, 8, 10, 8)
        right_lay.setSpacing(6)

        ai_hdr = QLabel("ASSISTENTE JARVIS · ANALISI FILE")
        ai_hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.09em; border: 0; background: transparent;"
        )
        right_lay.addWidget(ai_hdr)

        self._status_lbl = QLabel("0 file pronti per JARVIS · 0 B")
        self._status_lbl.setStyleSheet(
            "color: #00e5ff; font-family: 'Consolas', monospace; font-size: 10px; "
            "border: 0; background: transparent;"
        )
        right_lay.addWidget(self._status_lbl)

        quick_hdr = QLabel("AZIONI RAPIDE")
        quick_hdr.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        right_lay.addWidget(quick_hdr)

        self._analyze_btn = QPushButton("⚡ Analizza file")
        self._summarize_btn = QPushButton("☰ Riassumi")
        self._bugs_btn = QPushButton("⌖ Spiega / Trova bug")
        for btn, instruction in (
            (self._analyze_btn, "Analizza nel dettaglio i file importati: struttura, funzionamento, punti chiave ed eventuali criticità."),
            (self._summarize_btn, "Riassumi in modo chiaro e schematico il contenuto dei file importati."),
            (self._bugs_btn, "Spiega il codice o il documento importato e segnala eventuali bug, errori o miglioramenti."),
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_qss)
            btn.clicked.connect(lambda _checked=False, instr=instruction: self.send_to_jarvis(instr))
            right_lay.addWidget(btn)

        prompt_hdr = QLabel("ISTRUZIONE PERSONALIZZATA")
        prompt_hdr.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.08em; border: 0; background: transparent; margin-top: 4px;"
        )
        right_lay.addWidget(prompt_hdr)

        self._prompt_input = QPlainTextEdit()
        self._prompt_input.setPlaceholderText("Chiedi a JARVIS cosa fare con i file importati…")
        self._prompt_input.setStyleSheet(
            "QPlainTextEdit { background: #030910; color: #e2f8ff; "
            "border: 1px solid rgba(0, 212, 255, 65); border-radius: 2px; "
            "padding: 6px; font-family: 'Segoe UI', sans-serif; font-size: 11.5px; }"
        )
        right_lay.addWidget(self._prompt_input, stretch=1)

        self._send_btn = QPushButton("▶ INVIA A JARVIS")
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #000000; color: #00e5ff; "
            "border: 1px solid #00e5ff; border-radius: 2px; padding: 7px 10px; "
            "font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: bold; letter-spacing: 0.08em; } "
            "QPushButton:hover { background: #00e5ff; color: #000000; }"
        )
        self._send_btn.clicked.connect(self._send_custom_prompt)
        right_lay.addWidget(self._send_btn)

        splitter.addWidget(right_frame)
        splitter.setSizes([230, 560, 290])
        root.addWidget(splitter, stretch=1)

    def _add_welcome_tab(self) -> None:
        self._welcome_widget = QPlainTextEdit()
        self._welcome_widget.setReadOnly(True)
        self._welcome_widget.setFont(QFont("Consolas", 10))
        self._welcome_widget.setStyleSheet(
            "QPlainTextEdit { background: #000000; color: #7dc8e8; border: 0; padding: 12px; }"
        )
        self._welcome_widget.setPlainText(
            "LABORATORIO IDE // J.A.R.V.I.S.\n"
            "================================\n\n"
            "• Trascina qui (o in qualsiasi punto dell'HUD) uno o più file.\n"
            "• Ogni file viene aperto in una scheda separata nell'editor.\n"
            "• Usa i pulsanti a destra ('Analizza file', 'Riassumi', 'Spiega / Trova bug')\n"
            "  oppure scrivi una richiesta personalizzata e clicca INVIA A JARVIS.\n"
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
        paths = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]
        if paths:
            self.import_files(paths)
            event.acceptProposedAction()
            return
        event.ignore()

    def import_files(self, paths: list[str | Path]) -> list[Path]:
        """Import one or more files into Explorer and open editor tabs for each."""
        added: list[Path] = []
        first_widget: QWidget | None = None
        existing_keys = {str(p.resolve()) for p in self._files}

        for raw in paths:
            try:
                p = Path(raw).expanduser().resolve()
            except OSError:
                continue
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

            size_txt = _format_size(p.stat().st_size)
            item = QListWidgetItem(f"📄 {p.name} ({size_txt})")
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(key)
            self._file_list.addItem(item)

            w = self._create_file_tab(p)
            if first_widget is None:
                first_widget = w

        if self._files and self._welcome_widget is not None:
            idx = self._editor_tabs.indexOf(self._welcome_widget)
            if idx != -1:
                self._editor_tabs.removeTab(idx)
                self._welcome_widget.deleteLater()
                self._welcome_widget = None

        if first_widget is not None:
            self._editor_tabs.setCurrentWidget(first_widget)
        self._refresh_status()
        return added

    def _create_file_tab(self, path: Path) -> QWidget:
        key = str(path.resolve())
        existing = self._tab_by_path.get(key)
        if existing is not None:
            return existing

        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setProperty("jarvis_file_path", key)
        view.setFont(QFont("Consolas", 10))
        view.setStyleSheet(
            "QPlainTextEdit { background: #000000; color: #d8f6ff; border: 0; padding: 8px; } "
            "QScrollBar:vertical { background: transparent; width: 5px; } "
            "QScrollBar::handle:vertical { background: #1d4e78; border-radius: 2px; }"
        )
        preview, _is_bin = _read_preview_text(path)
        view.setPlainText(preview)

        self._tab_by_path[key] = view
        self._editor_tabs.addTab(view, path.name)
        return view

    def _on_file_item_clicked(self, item: QListWidgetItem) -> None:
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        w = self._tab_by_path.get(key)
        if w is None:
            p = Path(key)
            if p.is_file():
                w = self._create_file_tab(p)
        if w is not None:
            self._editor_tabs.setCurrentWidget(w)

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

    def _browse_files(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(
            self,
            "Importa file nel Laboratorio IDE",
            str(Path.home()),
            "Tutti i file (*.*)",
        )
        if chosen:
            self.import_files(chosen)

    def _refresh_status(self) -> None:
        total_bytes = 0
        for p in self._files:
            with contextlib.suppress(OSError):
                total_bytes += p.stat().st_size
        n = len(self._files)
        self._status_lbl.setText(f"{n} file pront{'o' if n == 1 else 'i'} per JARVIS · {_format_size(total_bytes)}")

    def imported_paths(self) -> list[Path]:
        return list(self._files)

    def clear_files(self) -> None:
        self._files.clear()
        self._tab_by_path.clear()
        self._file_list.clear()
        while self._editor_tabs.count() > 0:
            w = self._editor_tabs.widget(0)
            self._editor_tabs.removeTab(0)
            if w is not None:
                w.deleteLater()
        self._welcome_widget = None
        self._add_welcome_tab()
        self._refresh_status()

    def build_jarvis_prompt(self, instruction: str) -> str:
        clean_instr = str(instruction or "").strip() or "Analizza i file importati e descrivili in italiano."
        if not self._files:
            return clean_instr

        current = self._editor_tabs.currentWidget()
        active_key = str(current.property("jarvis_file_path") or "") if current is not None else ""
        ordered = sorted(
            self._files,
            key=lambda p: (0 if str(p.resolve()) == active_key else 1),
        )

        sections: list[str] = []
        budget = _MAX_PROMPT_CHARS
        for p in ordered:
            preview, _ = _read_preview_text(p, max_bytes=12_000)
            header = f"=== FILE: {p.name} ({p}) ===\n"
            if budget <= len(header) + 64:
                sections.append(f"=== FILE: {p.name} ({p}) ===\n[Contenuto omesso per limite lunghezza prompt]")
                continue
            take = min(len(preview), budget - len(header))
            body = preview[:take]
            if take < len(preview):
                body += "\n...[troncato]"
            sections.append(header + body)
            budget -= len(header) + len(body) + 2

        return (
            f"{clean_instr}\n\n"
            f"Contesto dal Laboratorio IDE ({len(self._files)} file importati):\n\n"
            + "\n\n".join(sections)
        )

    def send_to_jarvis(self, instruction: str) -> str | None:
        if not self._files:
            self._status_lbl.setText("Importa prima almeno un file (drag & drop o + Importa).")
            return None
        prompt = self.build_jarvis_prompt(instruction)
        if callable(self._on_send_text):
            self._on_send_text(prompt)
        return prompt

    def _send_custom_prompt(self) -> None:
        text = self._prompt_input.toPlainText().strip()
        if not text:
            text = "Analizza i file importati e rispondi alle mie domande."
        sent = self.send_to_jarvis(text)
        if sent is not None:
            self._prompt_input.clear()
