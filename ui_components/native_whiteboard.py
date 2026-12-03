"""Native PyQt6 QGraphicsView + QSvgRenderer whiteboard for 13 study & geo map types."""

from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtSvgWidgets import QGraphicsSvgItem
from PyQt6.QtWidgets import (
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.study_maps import default_maps_dir
from ui_components.theme import C


class _ZoomableGraphicsView(QGraphicsView):
    """Smooth pan/zoom SVG canvas without HTML/WebEngine overhead."""

    def __init__(self, scene: QGraphicsScene, parent=None) -> None:
        super().__init__(scene, parent)
        self._zoom_factor = 1.0
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setStyleSheet(f"QGraphicsView {{ background: #020c14; border: 1px solid {C.BORDER}; }}")

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        self.zoom_by(1.15 if delta > 0 else 1 / 1.15)
        event.accept()

    def zoom_by(self, factor: float) -> float:
        target = max(0.35, min(4.0, self._zoom_factor * factor))
        applied = target / self._zoom_factor
        self._zoom_factor = target
        self.scale(applied, applied)
        return self._zoom_factor

    def reset_zoom(self, item: QGraphicsSvgItem | None = None) -> None:
        self.resetTransform()
        self._zoom_factor = 1.0
        if item is not None and not item.boundingRect().isEmpty():
            self.fitInView(item, Qt.AspectRatioMode.KeepAspectRatio)


class NativeStudyWhiteboard(QWidget):
    """Pure PyQt6 interactive whiteboard widget rendering study_maps SVG output."""

    def __init__(self, *, on_close=None, parent=None) -> None:
        super().__init__(parent)
        self._on_close = on_close
        self._current_title = "Mappa di Studio"
        self._current_map_type = "mind_map"
        self._current_svg = ""
        self._renderer = QSvgRenderer(self)
        self._svg_item: QGraphicsSvgItem | None = None

        self.setObjectName("NativeStudyWhiteboard")
        self.setStyleSheet(f"QWidget#NativeStudyWhiteboard {{ background: {C.DARK}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)

        self._title_label = QLabel("LAVAGNA STUDIO")
        self._title_label.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._title_label.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        header.addWidget(self._title_label)

        self._badge_label = QLabel("MAPPA")
        self._badge_label.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._badge_label.setStyleSheet(
            f"color: {C.ACC}; border: 1px solid {C.BORDER}; border-radius: 4px; padding: 2px 6px;"
        )
        header.addWidget(self._badge_label)
        header.addStretch(1)

        btn_css = (
            f"QPushButton {{ background: {C.PANEL}; color: {C.PRI}; "
            f"border: 1px solid {C.BORDER}; border-radius: 4px; padding: 3px 8px; "
            f"font-family: 'Courier New'; font-size: 11px; }}"
            f"QPushButton:hover {{ border-color: {C.PRI}; }}"
        )
        for text, slot in (
            ("Zoom −", self.zoom_out),
            ("Zoom +", self.zoom_in),
            ("Reset", self.reset_zoom),
            ("Esporta SVG", lambda: self.export_svg()),
            ("Esporta PNG", lambda: self.export_png()),
            ("✕ Chiudi", self.close_board),
        ):
            btn = QPushButton(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_css)
            btn.clicked.connect(slot)
            header.addWidget(btn)

        root.addLayout(header)

        self._scene = QGraphicsScene(self)
        self._view = _ZoomableGraphicsView(self._scene, self)
        root.addWidget(self._view, stretch=1)

        self._status_label = QLabel("Pronta · trascina per spostarti, rotella per zoomare.")
        self._status_label.setFont(QFont("Courier New", 8))
        self._status_label.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        root.addWidget(self._status_label)

    def load_svg(self, *, title: str, map_type: str, label: str, svg_xml: str) -> bool:
        self._current_title = str(title or "Mappa di Studio").strip()
        self._current_map_type = str(map_type or "mind_map").strip()
        self._current_svg = str(svg_xml or "")
        self._title_label.setText(self._current_title)
        self._badge_label.setText(str(label or self._current_map_type).upper())

        self._scene.clear()
        self._svg_item = None
        if not self._current_svg:
            self._status_label.setText("Nessun contenuto SVG.")
            return False

        loaded = self._renderer.load(QByteArray(self._current_svg.encode("utf-8")))
        if not loaded or not self._renderer.isValid():
            self._status_label.setText("Errore caricamento SVG nella lavagna.")
            return False

        item = QGraphicsSvgItem()
        item.setSharedRenderer(self._renderer)
        self._scene.addItem(item)
        self._scene.setSceneRect(item.boundingRect())
        self._svg_item = item
        self._view.reset_zoom(item)
        self._status_label.setText("Mappa caricata · trascina per spostarti, rotella per zoom.")
        return True

    def zoom_in(self) -> float:
        return self._view.zoom_by(1.15)

    def zoom_out(self) -> float:
        return self._view.zoom_by(1 / 1.15)

    def reset_zoom(self) -> None:
        self._view.reset_zoom(self._svg_item)

    def _safe_slug(self) -> str:
        return (
            re.sub(r"[^a-zA-Z0-9_-]+", "_", self._current_title).strip("_")[:60]
            or "mappa"
        )

    def export_svg(self, output_dir: Path | None = None) -> Path:
        if not self._current_svg:
            raise ValueError("Nessuna mappa attiva da esportare in SVG.")
        target_dir = Path(output_dir).expanduser().resolve() if output_dir else default_maps_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{self._safe_slug()}.svg"
        path.write_text(self._current_svg, encoding="utf-8")
        self._status_label.setText(f"SVG esportato: {path}")
        return path

    def export_png(self, output_dir: Path | None = None) -> Path:
        if not self._renderer.isValid():
            raise ValueError("Nessuna mappa SVG valida da esportare in PNG.")
        target_dir = Path(output_dir).expanduser().resolve() if output_dir else default_maps_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        size = self._renderer.defaultSize()
        w = max(800, size.width())
        h = max(500, size.height())
        image = QImage(w, h, QImage.Format.Format_ARGB32)
        image.fill(QColor("#020c14"))
        painter = QPainter(image)
        try:
            self._renderer.render(painter, QRectF(0, 0, w, h))
        finally:
            painter.end()
        path = target_dir / f"{self._safe_slug()}.png"
        if not image.save(str(path), "PNG"):
            raise OSError(f"Impossibile salvare PNG in {path}")
        self._status_label.setText(f"PNG esportato: {path}")
        return path

    def clear(self) -> None:
        self._scene.clear()
        self._svg_item = None
        self._current_svg = ""

    def close_board(self) -> None:
        self.clear()
        if callable(self._on_close):
            self._on_close()
