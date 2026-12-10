"""Chat stream of the native HUD: one widget per message, so a message can host live Qt widgets.

A ``QTextBrowser`` cannot embed widgets such as a ``QProgressBar``. The stream is a ``QScrollArea`` holding a
``QVBoxLayout`` of ``ChatMessageWidget`` items; a message that started a background task carries its
``TaskRow`` right under its text. ``toPlainText`` / ``toHtml`` / ``clear`` keep the small API the HUD used
on the old text browser.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from ui_components.mark58_deck import M58

BOTTOM_TOLERANCE_PX = 4


class ChatMessageWidget(QFrame):
    """One chat message: rich text plus an optional area for inline widgets (e.g. a background task bar)."""

    link_clicked = pyqtSignal(str)

    def __init__(self, role: str, html_text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.role = role
        self.html = html_text
        self.setObjectName("chatMessage")
        self.setStyleSheet("#chatMessage { background: transparent; border: 0; } QLabel { background: transparent; border: 0; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.text_label = QLabel(html_text)
        self.text_label.setTextFormat(Qt.TextFormat.RichText)
        self.text_label.setWordWrap(True)
        self.text_label.setOpenExternalLinks(False)
        self.text_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.text_label.linkActivated.connect(self.link_clicked)
        lay.addWidget(self.text_label)
        self._inline = QVBoxLayout()
        self._inline.setContentsMargins(0, 0, 0, 4)
        self._inline.setSpacing(4)
        lay.addLayout(self._inline)
        self.inline_widgets: list[QWidget] = []

    def attach_widget(self, widget: QWidget) -> None:
        """Place a live widget inside this message, below its text."""
        self._inline.addWidget(widget)
        self.inline_widgets.append(widget)

    def plain_text(self) -> str:
        doc = QTextDocument()
        doc.setHtml(self.html)
        return doc.toPlainText()


class ChatStreamView(QScrollArea):
    """Scrollable list of ``ChatMessageWidget`` that follows the newest message."""

    link_clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(
            "QScrollArea { background: transparent; border: 0; } "
            "QScrollBar:vertical { background: transparent; width: 4px; margin: 2px 0; } "
            f"QScrollBar::handle:vertical {{ background: {M58.BORDER_B}; border-radius: 2px; min-height: 16px; }} "
            f"QScrollBar::handle:vertical:hover {{ background: {M58.PRI}; }} "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.viewport().setStyleSheet("background: transparent;")
        self._content = QWidget()
        self._content.setObjectName("chatContent")
        self._content.setStyleSheet("#chatContent { background: transparent; }")
        self._lay = QVBoxLayout(self._content)
        self._lay.setContentsMargins(0, 0, 4, 0)
        self._lay.setSpacing(6)
        self._lay.addStretch(1)
        self.setWidget(self._content)
        self.messages: list[ChatMessageWidget] = []
        self._follow = True
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._on_range_changed)
        bar.valueChanged.connect(self._on_value_changed)

    def add_message(self, role: str, html_text: str) -> ChatMessageWidget:
        message = ChatMessageWidget(role, html_text, self._content)
        message.link_clicked.connect(self.link_clicked)
        self._lay.insertWidget(self._lay.count() - 1, message)
        self.messages.append(message)
        self.scroll_to_bottom()
        return message

    def scroll_to_bottom(self) -> None:
        self._follow = True
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_range_changed(self, _low: int, high: int) -> None:
        # The layout grows after the widget is added (and when an inline widget changes size): stay on the newest line.
        if self._follow:
            self.verticalScrollBar().setValue(high)

    def _on_value_changed(self, value: int) -> None:
        self._follow = value >= self.verticalScrollBar().maximum() - BOTTOM_TOLERANCE_PX

    def clear(self) -> None:
        for message in self.messages:
            self._lay.removeWidget(message)
            message.hide()
            message.deleteLater()
        self.messages.clear()
        self._follow = True

    def _document(self) -> QTextDocument:
        doc = QTextDocument()
        doc.setHtml("".join(message.html for message in self.messages))
        return doc

    def toPlainText(self) -> str:
        return self._document().toPlainText()

    def toHtml(self) -> str:
        return self._document().toHtml()
