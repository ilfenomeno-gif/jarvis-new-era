"""Native PyQt6 QGraphicsView + QSvgRenderer whiteboard for 13 study & geo map types."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtSvgWidgets import QGraphicsSvgItem
from PyQt6.QtWidgets import (
    QComboBox,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from core.study_maps import default_maps_dir, generate_study_map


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
        self.setStyleSheet(
            "QGraphicsView { background: rgba(8, 18, 30, 198); "
            "border: 1px solid rgba(56, 189, 248, 125); border-radius: 8px; }"
        )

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

    def __init__(
        self,
        *,
        on_close=None,
        on_request_map: Callable[[str, str], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_close = on_close
        self._on_request_map = on_request_map
        self._current_title = "Mappa di Studio"
        self._current_map_type = "mind_map"
        self._current_svg = ""
        self._pages: list[dict[str, str]] = []
        self._renderer = QSvgRenderer(self)
        self._svg_item: QGraphicsSvgItem | None = None

        self.setObjectName("NativeStudyWhiteboard")
        self.setStyleSheet("QWidget#NativeStudyWhiteboard { background: transparent; color: #E2E8F0; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)

        self._title_label = QLabel("LAVAGNA STUDIO")
        self._title_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self._title_label.setStyleSheet("color: #38BDF8; background: transparent;")
        header.addWidget(self._title_label)

        self._badge_label = QLabel("MAPPA")
        self._badge_label.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        self._badge_label.setStyleSheet(
            "color: #F59E0B; background: rgba(12, 26, 44, 205); "
            "border: 1px solid rgba(56, 189, 248, 120); border-radius: 4px; padding: 2px 7px;"
        )
        header.addWidget(self._badge_label)
        header.addStretch(1)

        btn_css = (
            "QPushButton { background: rgba(12, 26, 44, 202); color: #7DD3FC; "
            "border: 1px solid rgba(56, 189, 248, 125); border-radius: 4px; padding: 3px 8px; "
            "font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold; } "
            "QPushButton:hover { border-color: #7DD3FC; background: rgba(30, 58, 95, 225); color: #F8FAFC; }"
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

        # Page tabs + quick-generate template buttons so the board is multi-page & never blank
        pages_bar = QHBoxLayout()
        pages_bar.setContentsMargins(0, 0, 0, 0)
        pages_bar.setSpacing(6)

        self._page_tabs = QTabBar()
        self._page_tabs.setTabsClosable(True)
        self._page_tabs.setExpanding(False)
        self._page_tabs.setStyleSheet(
            "QTabBar::tab { background: rgba(12, 26, 44, 195); color: #94A3B8; "
            "border: 1px solid rgba(56, 189, 248, 95); border-bottom: 0; border-radius: 3px; "
            "padding: 4px 10px; font-family: 'Consolas', monospace; font-size: 10px; margin-right: 3px; } "
            "QTabBar::tab:selected { background: rgba(14, 42, 72, 220); color: #7DD3FC; border-color: #38BDF8; font-weight: bold; }"
        )
        self._page_tabs.currentChanged.connect(self._on_page_tab_changed)
        self._page_tabs.tabCloseRequested.connect(self._close_page_tab)
        pages_bar.addWidget(self._page_tabs, stretch=1)

        tpl_css = (
            "QPushButton { background: rgba(12, 26, 44, 202); color: #7DD3FC; "
            "border: 1px solid rgba(56, 189, 248, 125); border-radius: 3px; padding: 2px 7px; "
            "font-family: 'Consolas', monospace; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { border-color: #7DD3FC; color: #F8FAFC; background: rgba(30, 58, 95, 225); }"
        )
        for tpl_label, mtype in (
            ("+ Concettuale", "concept_map"),
            ("+ Mentale", "mind_map"),
            ("+ Timeline", "timeline"),
            ("+ Flowchart", "flowchart"),
        ):
            tbtn = QPushButton(tpl_label)
            tbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            tbtn.setStyleSheet(tpl_css)
            tbtn.clicked.connect(lambda _c=False, mt=mtype: self.generate_quick_map(mt))
            pages_bar.addWidget(tbtn)
        root.addLayout(pages_bar)

        # Free-topic map request bar (concept_map, mind_map, timeline, flowchart, ecc.)
        topic_bar = QHBoxLayout()
        topic_bar.setContentsMargins(10, 4, 10, 4)
        topic_bar.setSpacing(6)
        topic_lbl = QLabel("CREA SU TEMA")
        topic_lbl.setStyleSheet(
            "color: #7DD3FC; font-family: 'Consolas', monospace; font-size: 9px; font-weight: bold;"
        )
        topic_bar.addWidget(topic_lbl)

        self._type_combo = QComboBox()
        for kind, label in (
            ("concept_map", "Mappa Concettuale"),
            ("mind_map", "Mappa Mentale"),
            ("timeline", "Timeline"),
            ("flowchart", "Flowchart"),
            ("comparison_matrix", "Matrice Comparativa"),
            ("ishikawa", "Ishikawa"),
            ("tree_pyramid", "Albero / Piramide"),
            ("bullet_map", "Schema a Punti"),
        ):
            self._type_combo.addItem(label, kind)
        self._type_combo.setStyleSheet(
            "QComboBox { background: rgba(12, 26, 44, 202); color: #E2E8F0; border: 1px solid rgba(56, 189, 248, 120); "
            "border-radius: 4px; padding: 3px 8px; font-family: 'Segoe UI', sans-serif; font-size: 10px; } "
            "QComboBox QAbstractItemView { background: #0A1A2B; color: #E2E8F0; selection-background-color: #1E3A5F; }"
        )
        topic_bar.addWidget(self._type_combo)

        self._topic_input = QLineEdit()
        self._topic_input.setPlaceholderText(
            "Chiedi qualsiasi argomento (es. filosofia, epoca romana, algoritmo di Dijkstra)…"
        )
        self._topic_input.setStyleSheet(
            "QLineEdit { background: rgba(8, 18, 30, 205); color: #F8FAFC; border: 1px solid rgba(56, 189, 248, 130); "
            "border-radius: 4px; padding: 4px 8px; font-family: 'Segoe UI', sans-serif; font-size: 11px; }"
        )
        self._topic_input.returnPressed.connect(lambda: self.request_topic_map())
        topic_bar.addWidget(self._topic_input, stretch=1)

        self._create_topic_btn = QPushButton("Crea Mappa")
        self._create_topic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_topic_btn.setStyleSheet(
            "QPushButton { background: rgba(18, 28, 41, 212); color: #F59E0B; border: 1px solid #F59E0B; "
            "border-radius: 4px; padding: 4px 12px; font-family: 'Consolas', monospace; "
            "font-size: 10px; font-weight: bold; } "
            "QPushButton:hover { background: #F59E0B; color: #0A111A; }"
        )
        self._create_topic_btn.clicked.connect(lambda: self.request_topic_map())
        topic_bar.addWidget(self._create_topic_btn)
        root.addLayout(topic_bar)

        self._scene = QGraphicsScene(self)
        self._view = _ZoomableGraphicsView(self._scene, self)
        root.addWidget(self._view, stretch=1)

        self._status_label = QLabel("Pronta · trascina per spostarti, rotella per zoomare.")
        self._status_label.setFont(QFont("Consolas", 8))
        self._status_label.setStyleSheet("color: #94A3B8; background: transparent;")
        root.addWidget(self._status_label)

    def _render_current_svg(self, *, title: str, map_type: str, label: str, svg_xml: str) -> bool:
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
        self._status_label.setText(
            f"Pagina {max(1, self._page_tabs.currentIndex() + 1)}/{max(1, len(self._pages))} · "
            "trascina per spostarti, rotella per zoom."
        )
        return True

    def set_status_message(self, message: str) -> None:
        """Update the whiteboard status indicator without touching other HUD chats."""
        clean = str(message or "").strip()
        if clean:
            self._status_label.setText(clean[:200])

    def load_svg(self, *, title: str, map_type: str, label: str, svg_xml: str) -> bool:
        clean_title = str(title or "Mappa di Studio").strip()
        clean_type = str(map_type or "mind_map").strip()
        clean_label = str(label or clean_type).strip()
        clean_svg = str(svg_xml or "")
        if not clean_svg:
            self._scene.clear()
            self._svg_item = None
            self._current_svg = ""
            self._status_label.setText("Nessun contenuto SVG.")
            return False

        match_idx = next(
            (
                i
                for i, page in enumerate(self._pages)
                if page["title"] == clean_title and page["map_type"] == clean_type
            ),
            None,
        )
        entry = {
            "title": clean_title,
            "map_type": clean_type,
            "label": clean_label,
            "svg": clean_svg,
        }
        self._page_tabs.blockSignals(True)
        try:
            if match_idx is not None:
                self._pages[match_idx] = entry
                self._page_tabs.setTabText(match_idx, f"{match_idx + 1:02d} · {clean_title[:22]}")
                self._page_tabs.setCurrentIndex(match_idx)
            else:
                self._pages.append(entry)
                new_idx = self._page_tabs.addTab(
                    f"{len(self._pages):02d} · {clean_title[:22]}"
                )
                self._page_tabs.setCurrentIndex(new_idx)
        finally:
            self._page_tabs.blockSignals(False)

        return self._render_current_svg(
            title=clean_title,
            map_type=clean_type,
            label=clean_label,
            svg_xml=clean_svg,
        )

    def _on_page_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self._pages):
            page = self._pages[index]
            self._render_current_svg(
                title=page["title"],
                map_type=page["map_type"],
                label=page["label"],
                svg_xml=page["svg"],
            )

    def _close_page_tab(self, index: int) -> None:
        if not (0 <= index < len(self._pages)):
            return
        self._pages.pop(index)
        self._page_tabs.blockSignals(True)
        try:
            self._page_tabs.removeTab(index)
            for idx, page in enumerate(self._pages):
                self._page_tabs.setTabText(idx, f"{idx + 1:02d} · {page['title'][:22]}")
        finally:
            self._page_tabs.blockSignals(False)

        if not self._pages:
            self._scene.clear()
            self._svg_item = None
            self._current_svg = ""
            self._title_label.setText("LAVAGNA STUDIO")
            self._badge_label.setText("MAPPA")
            self._status_label.setText("Nessuna pagina aperta — usa i pulsanti + sopra per creare una mappa.")
            return

        next_idx = min(index, len(self._pages) - 1)
        self._page_tabs.setCurrentIndex(next_idx)
        self._on_page_tab_changed(next_idx)

    def generate_quick_map(self, map_type: str, title: str | None = None) -> bool:
        """Create and open a ready-to-inspect SVG study map in a new whiteboard tab."""
        templates: dict[str, tuple[str, dict]] = {
            "concept_map": (
                "Lavagna Studio · Panoramica",
                {
                    "nodes": [
                        {"id": "1", "label": "J.A.R.V.I.S."},
                        {"id": "2", "label": "Mappe Studio"},
                        {"id": "3", "label": "Laboratorio IDE"},
                        {"id": "4", "label": "Esporta SVG / PNG"},
                    ],
                    "edges": [
                        {"from": "1", "to": "2", "label": "genera"},
                        {"from": "1", "to": "3", "label": "analizza file"},
                        {"from": "2", "to": "4", "label": "salva"},
                    ],
                },
            ),
            "mind_map": (
                "Mappa Mentale Rapida",
                {
                    "branches": [
                        {"title": "Concetti Chiave", "items": ["Idea principale", "Dettagli"]},
                        {"title": "Azioni", "items": ["Zoom & Pan", "Export SVG/PNG"]},
                        {"title": "Fonti", "items": ["Voce / Chat", "Laboratorio IDE"]},
                    ],
                },
            ),
            "timeline": (
                "Timeline Operativa",
                {
                    "events": [
                        {"date": "Fase 1", "title": "Acquisizione", "detail": "Raccolta dati o file"},
                        {"date": "Fase 2", "title": "Analisi", "detail": "Sintesi e collegamenti"},
                        {"date": "Fase 3", "title": "Output", "detail": "Mappa ed export"},
                    ],
                },
            ),
            "flowchart": (
                "Flusso Decisionale",
                {
                    "steps": [
                        "Input Utente",
                        "Analisi JARVIS",
                        "Generazione Mappa",
                        "Verifica & Export",
                    ],
                },
            ),
        }
        default_title, data = templates.get(map_type, templates["concept_map"])
        chosen_title = title or f"{default_title} ({len(self._pages) + 1})"
        res = generate_study_map(map_type, chosen_title, data=data)
        return self.load_svg(
            title=res["title"],
            map_type=res["map_type"],
            label=res["label"],
            svg_xml=res["svg"],
        )

    def request_topic_map(self, map_type: str | None = None, topic: str | None = None) -> bool:
        """Create a topic-anchored starter map immediately and trigger rich JARVIS generation."""
        mtype = str(map_type or self._type_combo.currentData() or "concept_map").strip().casefold()
        clean_topic = str(topic if topic is not None else self._topic_input.text()).strip()
        if not clean_topic:
            return self.generate_quick_map(mtype)

        starter_data: dict[str, dict] = {
            "concept_map": {
                "nodes": [
                    {"id": "1", "label": clean_topic[:36]},
                    {"id": "2", "label": "Concetti Chiave"},
                    {"id": "3", "label": "Origini & Contesto"},
                    {"id": "4", "label": "Applicazioni & Sintesi"},
                ],
                "edges": [
                    {"from": "1", "to": "2", "label": "struttura"},
                    {"from": "1", "to": "3", "label": "contesto"},
                    {"from": "2", "to": "4", "label": "collega"},
                ],
            },
            "mind_map": {
                "branches": [
                    {"title": "Nucleo", "items": [clean_topic[:32], "Definizioni"]},
                    {"title": "Temi Principali", "items": ["Concetti chiave", "Autori / Modelli"]},
                    {"title": "Relazioni", "items": ["Cause & Effetti", "Confronti"]},
                    {"title": "Sintesi", "items": ["Punti essenziali", "Esempi pratici"]},
                ],
            },
            "timeline": {
                "events": [
                    {"date": "Fase 1", "title": f"Origini: {clean_topic[:24]}", "detail": "Premesse iniziali"},
                    {"date": "Fase 2", "title": "Sviluppo", "detail": "Snodi principali"},
                    {"date": "Fase 3", "title": "Evoluzione", "detail": "Impatto e sintesi"},
                ],
            },
            "flowchart": {
                "steps": [
                    f"Input: {clean_topic[:28]}",
                    "Analisi & Scomposizione",
                    "Nodi & Relazioni",
                    "Sintesi Finale",
                ],
            },
        }
        res = generate_study_map(mtype, clean_topic, data=starter_data.get(mtype))
        ok = self.load_svg(
            title=res["title"],
            map_type=res["map_type"],
            label=res["label"],
            svg_xml=res["svg"],
        )
        if topic is None:
            self._topic_input.clear()
        if callable(self._on_request_map):
            self._on_request_map(mtype, clean_topic)
        return ok

    def ensure_default_page(self) -> bool:
        """Populate an initial starter map if the whiteboard is currently empty."""
        if self._pages and self._current_svg:
            return True
        return self.generate_quick_map("concept_map", title="Lavagna Studio · Panoramica")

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
        self._pages.clear()
        self._page_tabs.blockSignals(True)
        try:
            while self._page_tabs.count() > 0:
                self._page_tabs.removeTab(0)
        finally:
            self._page_tabs.blockSignals(False)
        self._scene.clear()
        self._svg_item = None
        self._current_svg = ""

    def close_board(self) -> None:
        self.clear()
        if callable(self._on_close):
            self._on_close()
