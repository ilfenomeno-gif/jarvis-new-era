"""Mark-LVIII PyQt6 Code Editor with syntax highlighting, line numbers, smart indent & Jedi completion."""

from __future__ import annotations

import contextlib
import keyword
import re
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, QStringListModel, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtWidgets import QCompleter, QPlainTextEdit, QTextEdit, QWidget

try:
    import jedi  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional runtime enhancement
    jedi = None  # type: ignore[assignment]


IDE_TEMPLATES: dict[str, tuple[str, str]] = {
    "Python Script": (
        "script.py",
        '"""Modulo generato nel Laboratorio IDE J.A.R.V.I.S."""\n\n'
        "from __future__ import annotations\n\n\n"
        "def main() -> None:\n"
        '    print("Mark-LVIII system ready.")\n\n\n'
        'if __name__ == "__main__":\n'
        "    main()\n",
    ),
    "Test Pytest": (
        "test_module.py",
        "from __future__ import annotations\n\n\n"
        "def test_sample() -> None:\n"
        "    assert 2 + 2 == 4\n",
    ),
    "App PyQt6": (
        "mini_app.py",
        "from __future__ import annotations\n\n"
        "import sys\n"
        "from PyQt6.QtWidgets import QApplication, QLabel, QWidget, QVBoxLayout\n\n\n"
        "def main() -> None:\n"
        "    app = QApplication(sys.argv)\n"
        "    win = QWidget()\n"
        '    win.setWindowTitle("J.A.R.V.I.S. Mini App")\n'
        '    win.setStyleSheet("background: #00060a; color: #00d4ff;")\n'
        "    lay = QVBoxLayout(win)\n"
        '    lay.addWidget(QLabel("MARK LVIII ONLINE"))\n'
        "    win.resize(360, 180)\n"
        "    win.show()\n"
        "    sys.exit(app.exec())\n\n\n"
        'if __name__ == "__main__":\n'
        "    main()\n",
    ),
    "HTML/JS App": (
        "index.html",
        "<!doctype html>\n"
        '<html lang="it">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        "  <title>Mark-LVIII App</title>\n"
        "  <style>\n"
        "    body { background: #00060a; color: #8ffcff; font-family: Consolas, monospace; }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        "  <h1>J.A.R.V.I.S. // MARK LVIII</h1>\n"
        '  <script>console.log("Online");</script>\n'
        "</body>\n"
        "</html>\n",
    ),
    "JSON Config": (
        "config.json",
        '{\n  "system": "JARVIS-MARK-LVIII",\n  "mode": "production",\n  "telemetry": true\n}\n',
    ),
    "File Vuoto": (
        "untitled.txt",
        "",
    ),
}

_LANGUAGE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Python": tuple(keyword.kwlist)
    + (
        "self",
        "cls",
        "len",
        "print",
        "range",
        "enumerate",
        "zip",
        "dict",
        "list",
        "set",
        "tuple",
        "str",
        "int",
        "float",
        "bool",
        "Path",
        "isinstance",
        "pytest",
    ),
    "JavaScript": (
        "async",
        "await",
        "break",
        "case",
        "catch",
        "class",
        "const",
        "continue",
        "default",
        "else",
        "export",
        "extends",
        "false",
        "finally",
        "for",
        "function",
        "if",
        "import",
        "let",
        "new",
        "null",
        "return",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "undefined",
        "var",
        "while",
        "console",
        "document",
        "window",
    ),
    "TypeScript": (
        "async",
        "await",
        "const",
        "let",
        "function",
        "interface",
        "type",
        "enum",
        "class",
        "export",
        "import",
        "return",
        "readonly",
        "string",
        "number",
        "boolean",
        "void",
    ),
}


def _fmt(color: str, *, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    if italic:
        fmt.setFontItalic(True)
    return fmt


class Mark58SyntaxHighlighter(QSyntaxHighlighter):
    """Lightweight multi-language live syntax highlighter in Mark-LVIII colors."""

    def __init__(self, document: QTextDocument, language: str = "Python") -> None:
        super().__init__(document)
        self._language = str(language or "Text")
        self._rules: list[tuple[re.Pattern[str], QTextCharFormat]] = []
        self._block_start: re.Pattern[str] | None = None
        self._block_end: re.Pattern[str] | None = None
        self._block_fmt = _fmt("#4a8fa3", italic=True)
        self._build_rules()

    def set_language(self, language: str) -> None:
        self._language = str(language or "Text")
        self._build_rules()
        self.rehighlight()

    def _build_rules(self) -> None:
        self._rules.clear()
        self._block_start = None
        self._block_end = None

        lang = self._language.casefold()
        kw_fmt = _fmt("#00d4ff", bold=True)
        def_fmt = _fmt("#00ff88", bold=True)
        str_fmt = _fmt("#ffb547")
        num_fmt = _fmt("#ff79c6")
        cmt_fmt = _fmt("#4a8fa3", italic=True)
        builtin_fmt = _fmt("#8ffcff")
        dec_fmt = _fmt("#ff79c6", bold=True)

        if lang == "python":
            kws = "|".join(re.escape(k) for k in keyword.kwlist)
            self._rules.extend([
                (re.compile(rf"\b(?:{kws})\b"), kw_fmt),
                (re.compile(r"\b(?:self|cls|True|False|None|int|str|float|bool|list|dict|set|tuple|len|print|range)\b"), builtin_fmt),
                (re.compile(r"(?<=\bdef\s)[A-Za-z_][A-Za-z0-9_]*"), def_fmt),
                (re.compile(r"(?<=\bclass\s)[A-Za-z_][A-Za-z0-9_]*"), def_fmt),
                (re.compile(r"@\w+(?:\.\w+)*"), dec_fmt),
                (re.compile(r"\b\d+(?:\.\d+)?\b"), num_fmt),
                (re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"'), str_fmt),
                (re.compile(r"'[^'\\]*(?:\\.[^'\\]*)*'"), str_fmt),
                (re.compile(r"#[^\n]*"), cmt_fmt),
            ])
        elif lang in {"javascript", "typescript"}:
            kws = "|".join(_LANGUAGE_KEYWORDS["JavaScript"])
            self._rules.extend([
                (re.compile(rf"\b(?:{kws}|interface|type|enum|readonly)\b"), kw_fmt),
                (re.compile(r"(?<=\bfunction\s)[A-Za-z_$][A-Za-z0-9_$]*"), def_fmt),
                (re.compile(r"\b\d+(?:\.\d+)?\b"), num_fmt),
                (re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"'), str_fmt),
                (re.compile(r"'[^'\\]*(?:\\.[^'\\]*)*'"), str_fmt),
                (re.compile(r"`[^`\\]*(?:\\.[^`\\]*)*`"), str_fmt),
                (re.compile(r"//[^\n]*"), cmt_fmt),
            ])
            self._block_start = re.compile(r"/\*")
            self._block_end = re.compile(r"\*/")
        elif lang == "json":
            self._rules.extend([
                (re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"(?=\s*:)'), kw_fmt),
                (re.compile(r'(?<=:)\s*"[^"\\]*(?:\\.[^"\\]*)*"'), str_fmt),
                (re.compile(r"\b(?:true|false|null)\b"), def_fmt),
                (re.compile(r"-?\b\d+(?:\.\d+)?\b"), num_fmt),
            ])
        elif lang in {"html", "xml"}:
            self._rules.extend([
                (re.compile(r"</?[A-Za-z0-9:-]+|/?>"), kw_fmt),
                (re.compile(r"\b[A-Za-z:-]+(?==)"), def_fmt),
                (re.compile(r'"[^"]*"|\'[^\']*\''), str_fmt),
                (re.compile(r"<!--[^>]*-->"), cmt_fmt),
            ])
        elif lang == "css":
            self._rules.extend([
                (re.compile(r"[.#]?[A-Za-z_-][A-Za-z0-9_-]*(?=\s*\{)"), def_fmt),
                (re.compile(r"[A-Za-z-]+(?=\s*:)"), kw_fmt),
                (re.compile(r"#[0-9A-Fa-f]{3,8}\b|\b\d+(?:px|em|rem|%)\b"), num_fmt),
                (re.compile(r'"[^"]*"|\'[^\']*\''), str_fmt),
            ])
            self._block_start = re.compile(r"/\*")
            self._block_end = re.compile(r"\*/")
        elif lang in {"markdown"}:
            self._rules.extend([
                (re.compile(r"^#{1,6}\s.*$"), kw_fmt),
                (re.compile(r"`[^`]+`"), str_fmt),
                (re.compile(r"\*\*[^*]+\*\*"), def_fmt),
            ])
        else:
            self._rules.extend([
                (re.compile(r"\b\d+(?:\.\d+)?\b"), num_fmt),
                (re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"'), str_fmt),
                (re.compile(r"#[^\n]*"), cmt_fmt),
            ])

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self._rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)

        if self._block_start is None or self._block_end is None:
            self.setCurrentBlockState(0)
            return

        self.setCurrentBlockState(0)
        start = 0
        if self.previousBlockState() != 1:
            m = self._block_start.search(text)
            start = m.start() if m else -1
        while start >= 0:
            end_m = self._block_end.search(text, start)
            if end_m is None:
                self.setCurrentBlockState(1)
                self.setFormat(start, len(text) - start, self._block_fmt)
                break
            length = end_m.end() - start
            self.setFormat(start, length, self._block_fmt)
            next_m = self._block_start.search(text, end_m.end())
            start = next_m.start() if next_m else -1


class _LineNumberArea(QWidget):
    """Left line-number gutter synchronized with CodeEditorWidget."""

    def __init__(self, editor: CodeEditorWidget) -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.paint_line_numbers(event)


class CodeEditorWidget(QPlainTextEdit):
    """Mark-LVIII Code Editor with line numbers, smart indent, find/replace & Jedi completion."""

    cursor_position_changed = pyqtSignal(int, int)
    dirty_changed = pyqtSignal(bool)

    def __init__(
        self,
        *,
        language: str = "Python",
        file_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._language = str(language or "Text")
        self._file_path = file_path
        self._saved_text = ""
        self._dirty = False

        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setStyleSheet(
            "QPlainTextEdit { background: #00060a; color: #d8f8ff; border: 0; "
            "selection-background-color: #0d3347; selection-color: #ffffff; } "
            "QScrollBar:vertical { background: #010d14; width: 6px; } "
            "QScrollBar::handle:vertical { background: #1a5c7a; border-radius: 2px; min-height: 20px; } "
            "QScrollBar::handle:vertical:hover { background: #00d4ff; } "
            "QScrollBar:horizontal { background: #010d14; height: 6px; } "
            "QScrollBar::handle:horizontal { background: #1a5c7a; border-radius: 2px; min-width: 20px; }"
        )

        self._gutter = _LineNumberArea(self)
        self._highlighter = Mark58SyntaxHighlighter(self.document(), self._language)

        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated.connect(self._insert_completion)
        popup = self._completer.popup()
        if popup is not None:
            popup.setStyleSheet(
                "QListView { background: #010d14; color: #8ffcff; border: 1px solid #00d4ff; "
                "font-family: Consolas, monospace; font-size: 10px; } "
                "QListView::item:selected { background: #0d3347; color: #ffb547; }"
            )

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter_area)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.textChanged.connect(self._on_text_modified)
        self._update_gutter_width(0)
        self._highlight_current_line()

    def set_text_initial(self, text: str) -> None:
        """Load initial file text cleanly without marking the buffer dirty."""
        self.blockSignals(True)
        self.setPlainText(text)
        self.blockSignals(False)
        self._saved_text = self.toPlainText()
        self._set_dirty(False)
        self._update_gutter_width(0)
        self._highlight_current_line()

    def mark_saved(self) -> None:
        self._saved_text = self.toPlainText()
        self._set_dirty(False)

    def is_dirty(self) -> bool:
        return self._dirty

    def _set_dirty(self, dirty: bool) -> None:
        flag = bool(dirty)
        if flag == self._dirty:
            return
        self._dirty = flag
        self.dirty_changed.emit(flag)

    def _on_text_modified(self) -> None:
        self._set_dirty(self.toPlainText() != self._saved_text)

    def _on_cursor_moved(self) -> None:
        self._highlight_current_line()
        cur = self.textCursor()
        self.cursor_position_changed.emit(cur.blockNumber() + 1, cur.columnNumber() + 1)

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, _new_count: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_gutter_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def paint_line_numbers(self, event) -> None:
        painter = QPainter(self._gutter)
        if not painter.isActive():
            return
        try:
            painter.fillRect(event.rect(), QColor("#010d14"))
            painter.setPen(QColor("#0d3347"))
            painter.drawLine(self._gutter.width() - 1, event.rect().top(), self._gutter.width() - 1, event.rect().bottom())

            block = self.firstVisibleBlock()
            block_num = block.blockNumber()
            top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
            bottom = top + round(self.blockBoundingRect(block).height())
            cur_block = self.textCursor().blockNumber()
            font_h = self.fontMetrics().height()

            while block.isValid() and top <= event.rect().bottom():
                if block.isVisible() and bottom >= event.rect().top():
                    painter.setPen(QColor("#00d4ff" if block_num == cur_block else "#4a8fa3"))
                    painter.drawText(
                        0,
                        top,
                        self._gutter.width() - 6,
                        font_h,
                        Qt.AlignmentFlag.AlignRight,
                        str(block_num + 1),
                    )
                block = block.next()
                top = bottom
                bottom = top + round(self.blockBoundingRect(block).height())
                block_num += 1
        finally:
            painter.end()

    def _highlight_current_line(self) -> None:
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor("#061a26"))
        sel.format.setProperty(sel.format.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])

    def _current_word_prefix(self) -> str:
        cur = self.textCursor()
        cur.select(QTextCursor.SelectionType.WordUnderCursor)
        return cur.selectedText()

    def get_completions(self, prefix: str | None = None) -> list[str]:
        """Compute completion candidates via Jedi (Python) or local symbol/keyword scan."""
        cur = self.textCursor()
        source = self.toPlainText()
        line = cur.blockNumber() + 1
        col = cur.columnNumber()
        pref = prefix if prefix is not None else self._current_word_prefix()
        pref_low = pref.casefold()

        items: list[str] = []
        seen: set[str] = set()

        if self._language.casefold() == "python" and jedi is not None:
            with contextlib.suppress(Exception):
                path_arg = str(self._file_path) if self._file_path is not None else None
                script = jedi.Script(source, path=path_arg)
                for comp in script.complete(line, col):
                    name = str(getattr(comp, "name", "") or "")
                    if name and name not in seen and (not pref_low or name.casefold().startswith(pref_low)):
                        seen.add(name)
                        items.append(name)
                    if len(items) >= 40:
                        break

        if len(items) < 20:
            words = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{1,}\b", source)
            pool = list(_LANGUAGE_KEYWORDS.get(self._language, ())) + words
            for tok in pool:
                if tok not in seen and (not pref_low or tok.casefold().startswith(pref_low)) and tok != pref:
                    seen.add(tok)
                    items.append(tok)
                if len(items) >= 40:
                    break
        return items

    def trigger_completion(self) -> list[str]:
        """Show completion popup at the current cursor position and return candidates."""
        pref = self._current_word_prefix()
        items = self.get_completions(pref)
        if not items:
            if self._completer.popup() is not None:
                self._completer.popup().hide()
            return []
        self._completer_model.setStringList(items)
        self._completer.setCompletionPrefix("")
        popup = self._completer.popup()
        if popup is not None:
            popup.setCurrentIndex(self._completer_model.index(0, 0))
            cr = self.cursorRect()
            cr.setWidth(max(180, popup.sizeHintForColumn(0) + 28))
            self._completer.complete(cr)
        return items

    def _insert_completion(self, text: str) -> None:
        cur = self.textCursor()
        cur.select(QTextCursor.SelectionType.WordUnderCursor)
        existing = cur.selectedText()
        if existing and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", existing):
            cur.insertText(text)
        else:
            cur = self.textCursor()
            cur.insertText(text)
        self.setTextCursor(cur)

    def _handle_indent(self, unindent: bool = False) -> None:
        cur = self.textCursor()
        if not cur.hasSelection() and not unindent:
            cur.insertText("    ")
            return
        start = cur.selectionStart()
        end = cur.selectionEnd()
        cur.beginEditBlock()
        cur.setPosition(start)
        first_block = cur.blockNumber()
        cur.setPosition(end)
        last_block = cur.blockNumber()
        for blk_num in range(first_block, last_block + 1):
            blk = self.document().findBlockByNumber(blk_num)
            if not blk.isValid():
                continue
            c = QTextCursor(blk)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            if unindent:
                txt = blk.text()
                remove = 4 if txt.startswith("    ") else len(txt) - len(txt.lstrip(" "))
                for _ in range(min(4, remove)):
                    c.deleteChar()
            else:
                c.insertText("    ")
        cur.endEditBlock()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        popup = self._completer.popup()
        if popup is not None and popup.isVisible():
            if event.key() in (
                Qt.Key.Key_Enter,
                Qt.Key.Key_Return,
                Qt.Key.Key_Tab,
            ):
                event.ignore()
                return
            if event.key() == Qt.Key.Key_Escape:
                popup.hide()
                event.accept()
                return

        if (
            event.key() == Qt.Key.Key_Space
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            event.accept()
            self.trigger_completion()
            return

        if event.key() == Qt.Key.Key_Tab:
            event.accept()
            self._handle_indent(unindent=False)
            return

        if event.key() == Qt.Key.Key_Backtab:
            event.accept()
            self._handle_indent(unindent=True)
            return

        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur = self.textCursor()
            line_txt = cur.block().text()[: cur.columnNumber()]
            leading = line_txt[: len(line_txt) - len(line_txt.lstrip(" \t"))]
            extra = "    " if line_txt.rstrip().endswith((":", "{", "(")) else ""
            super().keyPressEvent(event)
            self.insertPlainText(leading + extra)
            return

        super().keyPressEvent(event)

    def find_text(self, query: str, *, forward: bool = True) -> bool:
        """Select next or previous match of query; wraps once around buffer boundaries."""
        if not query:
            return False
        flags = QTextDocument.FindFlag(0) if forward else QTextDocument.FindFlag.FindBackward
        if self.find(query, flags):
            return True
        cur = self.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.Start if forward else QTextCursor.MoveOperation.End)
        self.setTextCursor(cur)
        return self.find(query, flags)

    def replace_current(self, query: str, replacement: str) -> bool:
        """Replace current selection if it matches query, then move to next match."""
        if not query:
            return False
        cur = self.textCursor()
        if cur.hasSelection() and cur.selectedText() == query:
            cur.insertText(replacement)
            self.setTextCursor(cur)
            self.find_text(query, forward=True)
            return True
        if self.find_text(query, forward=True):
            cur = self.textCursor()
            cur.insertText(replacement)
            self.setTextCursor(cur)
            return True
        return False

    def replace_all(self, query: str, replacement: str) -> int:
        """Replace all occurrences of query inside the editor in one undoable edit."""
        if not query:
            return 0
        text = self.toPlainText()
        count = text.count(query)
        if count <= 0:
            return 0
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText(text.replace(query, replacement))
        cur.endEditBlock()
        return count
