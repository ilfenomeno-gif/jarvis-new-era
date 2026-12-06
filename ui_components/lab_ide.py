"""Antigravity-style 3-pane Laboratory IDE: Folder Tree Explorer, Decoded/Highlighted Tabs & JARVIS Slash Assistant."""

from __future__ import annotations

import contextlib
import html
import os
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QTextCursor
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


class JarvisLabIdeWidget(QWidget):
    """3-pane IDE page: Folder/File Explorer (left) | Decoded & Highlighted Editor (center) | JARVIS Assistant (right)."""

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

        btn_qss = (
            "QPushButton { background: #000000; color: #00e5ff; "
            "border: 1px solid rgba(0, 212, 255, 80); border-radius: 2px; "
            "padding: 2px 7px; font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { background: #072235; color: #ffffff; border-color: #00e5ff; }"
        )

        # ── Left Pane: Folder/Subfolder Explorer ────────────────────────────
        left_frame = QFrame()
        left_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        left_lay = QVBoxLayout(left_frame)
        left_lay.setContentsMargins(8, 8, 8, 8)
        left_lay.setSpacing(6)

        exp_hdr = QHBoxLayout()
        exp_hdr.setSpacing(4)
        exp_title = QLabel("EXPLORER")
        exp_title.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.09em; border: 0; background: transparent;"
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

        self._drop_banner = QLabel("Trascina qui file o intere cartelle\n(supporto binari, codice & documenti)")
        self._drop_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_banner.setWordWrap(True)
        self._drop_banner.setStyleSheet(
            "color: #6ea8c2; background: #030910; "
            "border: 1px dashed rgba(0, 212, 255, 85); border-radius: 2px; "
            "padding: 7px; font-family: 'Consolas', monospace; font-size: 9px;"
        )
        left_lay.addWidget(self._drop_banner)

        self._file_tree = QTreeWidget()
        self._file_tree.setHeaderHidden(True)
        self._file_tree.setStyleSheet(
            "QTreeWidget { background: #000000; color: #d8f6ff; border: 0; "
            "font-family: 'Consolas', monospace; font-size: 10px; } "
            "QTreeWidget::item { padding: 3px 4px; } "
            "QTreeWidget::item:selected { background: #082338; color: #00e5ff; }"
        )
        self._file_tree.itemClicked.connect(self._on_tree_item_clicked)
        left_lay.addWidget(self._file_tree, stretch=1)
        splitter.addWidget(left_frame)

        # ── Center Pane: Toolbar + Multi-Tab Decoded/Highlighted Editor ─────
        center_frame = QFrame()
        center_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        center_lay = QVBoxLayout(center_frame)
        center_lay.setContentsMargins(6, 4, 6, 4)
        center_lay.setSpacing(4)

        conv_bar = QHBoxLayout()
        conv_bar.setContentsMargins(2, 0, 2, 0)
        conv_bar.setSpacing(5)
        self._lang_badge = QLabel("PRONTO")
        self._lang_badge.setStyleSheet(
            "color: #00e5ff; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; border: 1px solid rgba(0, 212, 255, 65); "
            "border-radius: 2px; padding: 2px 6px; background: #030910;"
        )
        conv_bar.addWidget(self._lang_badge)
        conv_bar.addStretch(1)

        conv_lbl = QLabel("CONVERTI:")
        conv_lbl.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 8.5px; "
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
            "QTabWidget::pane { border: 0; background: #000000; } "
            "QTabBar::tab { background: #030910; color: #6ea8c2; "
            "border: 1px solid rgba(0, 212, 255, 45); border-bottom: 0; "
            "padding: 5px 10px; font-family: 'Consolas', monospace; font-size: 10px; margin-right: 2px; } "
            "QTabBar::tab:selected { background: #071e30; color: #00e5ff; border-color: #00e5ff; font-weight: bold; }"
        )
        self._editor_tabs.currentChanged.connect(self._on_tab_changed)
        self._editor_tabs.tabCloseRequested.connect(self._close_editor_tab)
        center_lay.addWidget(self._editor_tabs, stretch=1)
        self._add_welcome_tab()
        splitter.addWidget(center_frame)

        # ── Right Pane: JARVIS File Assistant & Slash Commands ──────────────
        right_frame = QFrame()
        right_frame.setStyleSheet(
            "QFrame { background: #000000; border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
        )
        right_lay = QVBoxLayout(right_frame)
        right_lay.setContentsMargins(10, 8, 10, 8)
        right_lay.setSpacing(6)

        ai_hdr = QLabel("ASSISTENTE JARVIS · ANALISI & CONVERSIONE")
        ai_hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        right_lay.addWidget(ai_hdr)

        self._status_lbl = QLabel("0 file pronti per JARVIS · 0 B")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(
            "color: #00e5ff; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "border: 0; background: transparent;"
        )
        right_lay.addWidget(self._status_lbl)

        self._analyze_btn = QPushButton("⚡ Analizza file")
        self._summarize_btn = QPushButton("☰ Riassumi")
        self._bugs_btn = QPushButton("⌖ Spiega / Trova bug")
        for btn, cmd in (
            (self._analyze_btn, "/analizza"),
            (self._summarize_btn, "/riassumi"),
            (self._bugs_btn, "/bug"),
        ):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_qss)
            btn.clicked.connect(lambda _c=False, c=cmd: self.send_to_jarvis(c))
            right_lay.addWidget(btn)

        slash_hint = QLabel(
            "Comandi /:\n"
            "/plan · /analizza · /riassumi · /bug\n"
            "/convert md|txt|json|html\n"
            "/albero · /mcp · /agenti"
        )
        slash_hint.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "border: 0; background: transparent; margin-top: 2px;"
        )
        right_lay.addWidget(slash_hint)

        self._chat_view = QTextBrowser()
        self._chat_view.setOpenExternalLinks(True)
        self._chat_view.setReadOnly(True)
        self._chat_view.setPlaceholderText("Chat IDE attiva — le risposte di J.A.R.V.I.S. compaiono qui…")
        self._chat_view.setStyleSheet(
            "QTextBrowser { background: #020810; color: #d8f2ff; "
            "border: 1px solid rgba(0, 212, 255, 65); border-radius: 2px; "
            "padding: 6px; font-family: 'Segoe UI', sans-serif; font-size: 11px; }"
        )
        right_lay.addWidget(self._chat_view, stretch=1)

        self._prompt_input = QPlainTextEdit()
        self._prompt_input.setFixedHeight(74)
        self._prompt_input.setPlaceholderText("Scrivi a J.A.R.V.I.S. o un comando / (es. /analizza, /convert md)…")
        self._prompt_input.setStyleSheet(
            "QPlainTextEdit { background: #030910; color: #e2f8ff; "
            "border: 1px solid rgba(0, 212, 255, 65); border-radius: 2px; "
            "padding: 6px; font-family: 'Segoe UI', sans-serif; font-size: 11px; }"
        )
        right_lay.addWidget(self._prompt_input)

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
        splitter.setSizes([240, 550, 290])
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
            "• Trascina file singoli, multipli o intere cartelle con sottocartelle.\n"
            "• I file binari (PDF, DOCX, XLSX, PPTX, ZIP, SQLite, Immagini, EXE/BIN)\n"
            "  vengono decodificati automaticamente.\n"
            "• I sorgenti hanno evidenziazione della sintassi automatica.\n"
            "• Converti qualsiasi file in .md, .txt, .json o .html dalla barra sopra\n"
            "  oppure usa comandi / come /convert md, /albero, /plan, /mcp, /agenti.\n"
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
                "QTextBrowser { background: #000000; color: #d8f6ff; border: 0; } "
                "QScrollBar:vertical { background: transparent; width: 5px; } "
                "QScrollBar::handle:vertical { background: #1d4e78; border-radius: 2px; }"
            )
            view.setHtml(highlight_code_html(decoded["text"], decoded["language"]))
        else:
            plain = QPlainTextEdit()
            plain.setReadOnly(True)
            plain.setFont(QFont("Consolas", 10))
            plain.setStyleSheet(
                "QPlainTextEdit { background: #000000; color: #d8f6ff; border: 0; padding: 8px; } "
                "QScrollBar:vertical { background: transparent; width: 5px; } "
                "QScrollBar::handle:vertical { background: #1d4e78; border-radius: 2px; }"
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
        self._status_lbl.setText(f"{n} file pront{'o' if n == 1 else 'i'} per JARVIS · {format_size(total_bytes)}")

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

    def append_chat(self, role: str, text: str) -> None:
        """Append a formatted chat bubble directly inside the IDE Assistant view."""
        clean = str(text or "").strip()
        if not clean:
            return
        ts = time.strftime("%H:%M")
        body = html.escape(clean).replace("\n", "<br>")
        if role == "user":
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#171108;"
                "border-right:3px solid #f5b041;border-top:1px solid #3a2a12;"
                "border-left:1px solid #3a2a12;border-bottom:1px solid #3a2a12;'>"
                f"<span style='color:#f5b041;font-family:Consolas,monospace;font-size:10.5px;'><b>[Tu]</b></span> "
                f"<span style='color:#fff3d6;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#9c7a44;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        elif role == "system":
            block = (
                "<div style='margin:3px 0;padding:5px 8px;background:#1a1008;"
                "border-left:3px solid #ff8c2b;border-top:1px solid #ff8c2b;'>"
                f"<span style='color:#ff8c2b;font-family:Consolas,monospace;font-size:10.5px;'><b>[Sistema]</b></span> "
                f"<span style='color:#ffdce3;font-size:11px;'>{body}</span> "
                f"<span style='color:#ff8c2b;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
                "</div>"
            )
        else:
            block = (
                "<div style='margin:3px 0;padding:6px 8px;background:#061829;"
                "border-left:3px solid #00d4ff;border-top:1px solid #164466;"
                "border-right:1px solid #164466;border-bottom:1px solid #164466;'>"
                f"<span style='color:#00d4ff;font-family:Consolas,monospace;font-size:10.5px;'><b>[JARVIS]</b></span> "
                f"<span style='color:#d8f2ff;font-size:11.5px;'>{body}</span> "
                f"<span style='color:#6a96b5;font-family:Consolas,monospace;font-size:9.5px;'>· {ts}</span>"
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
        text = self._prompt_input.toPlainText().strip() or "/analizza"
        sent = self.send_to_jarvis(text)
        if sent is not None:
            self._prompt_input.clear()
