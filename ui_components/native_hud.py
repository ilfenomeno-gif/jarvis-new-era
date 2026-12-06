"""Pure native PyQt6 JARVIS HUD replicating the entire HTML HUD without WebEngine."""

from __future__ import annotations

import html
import json
import math
import os
import platform
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is always installed in desktop env
    psutil = None  # type: ignore[assignment]

from PyQt6.QtCore import QPointF, QRectF, Qt, QThread, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient, QTextCursor
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ui_components.hud_host import use_hybrid_html_center
from ui_components.hud_widgets import (
    DigitalClockWidget,
    IntegrityChargeBar,
    JarvisBrandHeader,
    LiveLogWidget,
    MiniTelemetryRings,
    SubAgentsWidget,
    SystemBarsWidget,
    TopTimelineBar,
    VoiceWavePanel,
    WeatherHudWidget,
    WifiRadarWidget,
    compute_system_integrity,
)
from ui_components.hybrid_center import HybridHtmlCenterView
from ui_components.lab_ide import JarvisLabIdeWidget
from ui_components.native_hud_data import (
    DATA_SECTIONS,
    DEPENDENCIES_MAP,
    MODULES,
    MODULES_BY_ID,
    PALETTE,
    SCENARIOS,
    SYSTEM_ACTIONS,
)
from ui_components.native_whiteboard import NativeStudyWhiteboard

GAUGE_KEYS = ("CPU", "MEM", "NET", "GPU", "TMP", "UP", "PROC", "OS")


def _format_chat_html_text(text: str) -> str:
    """Escape HTML safely and render inline ``code`` spans cleanly."""
    escaped = html.escape(str(text))
    formatted = re.sub(
        r"`([^`]+)`",
        r"<code style='font-family:Consolas,monospace;background:#0a1c2e;"
        r"color:#7af3ff;padding:1px 4px;'>\1</code>",
        escaped,
    )
    return formatted.replace("\n", "<br>")


def _default_2d_safe_image_path() -> Path:
    repo_asset = Path(__file__).resolve().parent.parent / "assets" / "jarvis_2d_safe.jpg"
    if repo_asset.exists():
        return repo_asset
    return Path(r"C:\Users\PC\Downloads\images (1).jpg")


def _format_rate(value: float) -> str:
    if value < 1024:
        return f"{value:.0f} B/s"
    if value < 1_048_576:
        return f"{value / 1024:.0f} KB/s"
    return f"{value / 1_048_576:.1f} MB/s"


def _format_uptime(seconds: float) -> str:
    mins = int(seconds // 60)
    days = mins // 1440
    hours = (mins % 1440) // 60
    if days:
        return f"{days}g {hours}h"
    return f"{hours}h {mins % 60}m"


class NativeCircularGauge(QWidget):
    """Crisp circular arc telemetry gauge painted with QPainter."""

    def __init__(self, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._pct: float = 0.0
        self._text: str = "N/D"
        self.setMinimumSize(54, 62)

    def set_value(self, pct: float | None, text: str | None = None) -> None:
        if pct is None or not math.isfinite(pct):
            self._pct = 0.0
            self._text = text if text is not None else "N/D"
        else:
            self._pct = max(0.0, min(100.0, float(pct)))
            self._text = text if text is not None else f"{round(self._pct)}%"
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            side = min(self.width(), self.height() - 14)
            cx = self.width() / 2.0
            cy = side / 2.0 + 2.0
            radius = max(12.0, side / 2.0 - 4.0)
            rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)

            painter.setPen(QPen(QColor(0, 212, 255, 42), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawEllipse(rect)

            if self._pct > 0:
                color = (
                    QColor("#ff3355")
                    if self._pct > 90
                    else QColor("#ff6b00")
                    if self._pct > 70
                    else QColor("#00d4ff")
                )
                painter.setPen(QPen(color, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                span = -int(round(self._pct / 100.0 * 360 * 16))
                painter.drawArc(rect, 90 * 16, span)

            painter.setPen(QColor("#8ffcff"))
            painter.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text[:8])

            painter.setPen(QColor("#7aa5b6"))
            painter.setFont(QFont("Courier New", 7))
            painter.drawText(
                QRectF(0, self.height() - 14, self.width(), 14),
                Qt.AlignmentFlag.AlignCenter,
                self.key,
            )
        finally:
            painter.end()


class NativeWaveformWidget(QWidget):
    """Lightweight QPainter microphone/speech waveform."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._amp = 0.0
        self._phase = 0.0
        self.setMinimumSize(140, 42)
        self.setMaximumHeight(48)

    def set_level(self, level: float) -> None:
        self._amp = max(0.0, min(1.0, float(level)))
        self._phase += 0.35
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            mid = h / 2.0
            if self._amp <= 0.12:
                painter.setPen(QPen(QColor(0, 212, 255, 110), 1.5))
                painter.drawLine(0, int(mid), w, int(mid))
                return
            painter.setPen(QPen(QColor("#00d4ff"), 2.0))
            prev = QPointF(0.0, mid)
            for x in range(4, w + 1, 4):
                y = (
                    mid
                    + math.sin(x * 0.05 + self._phase) * (mid - 6) * self._amp * math.sin(x * 0.015 + self._phase * 0.5)
                    + math.sin(x * 0.13 - self._phase * 1.4) * 5.0 * self._amp
                )
                curr = QPointF(float(x), y)
                painter.drawLine(prev, curr)
                prev = curr
        finally:
            painter.end()


class NativeOrbitalCanvas(QWidget):
    """Interactive 2.5D orbital architecture map rendered purely via QPainter."""

    def __init__(
        self,
        *,
        on_pick: Callable[[str], None] | None = None,
        on_pick_sub: Callable[[dict[str, Any], int], None] | None = None,
        safe_image_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_pick = on_pick
        self._on_pick_sub = on_pick_sub
        self.selected_id = "core"
        self.view_id: str | None = None  # None = main system, else subsystem solar view
        self.top_view = False
        self.low_cpu = False
        self._safe_pixmap: QPixmap | None = None
        img_path = Path(safe_image_path) if safe_image_path else _default_2d_safe_image_path()
        if img_path.exists():
            pix = QPixmap(str(img_path))
            if not pix.isNull():
                self._safe_pixmap = pix
        self._yaw = 0.6
        self._pitch = 0.38
        self._zoom = 1.0
        self._t = 0.0
        self._amp = 0.25
        self._drag_pos: QPointF | None = None
        self._drag_moved = 0.0
        self._hit_targets: list[tuple[float, float, float, str, int | None]] = []
        self._pulse_edge: tuple[str, str, float] | None = None

        self.setMinimumSize(320, 260)
        self._timer = QTimer(self)
        self._timer.setInterval(40)  # 25 FPS max, stops cleanly in low-CPU mode
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def stop_timer(self) -> None:
        self._timer.stop()

    def set_low_cpu(self, enabled: bool) -> None:
        self.low_cpu = bool(enabled)
        if self.low_cpu:
            self._timer.stop()
        elif not self._timer.isActive():
            self._timer.start()
        self.update()

    def set_top_view(self, on: bool | None = None) -> bool:
        self.top_view = (not self.top_view) if on is None else bool(on)
        self._pitch = 1.25 if self.top_view else 0.38
        self.update()
        return self.top_view

    def set_amp(self, amp: float) -> None:
        self._amp = max(0.0, min(1.0, float(amp)))
        if self.low_cpu:
            self.update()

    def trigger_pulse(self, src_id: str, dst_id: str) -> None:
        self._pulse_edge = (src_id, dst_id, time.monotonic())
        self.update()

    def pick(self, module_id: str) -> None:
        if module_id in MODULES_BY_ID:
            self.selected_id = module_id
            self.update()

    def open_system(self, module_id: str | None) -> None:
        if module_id and module_id != "core" and module_id in MODULES_BY_ID:
            self.view_id = module_id
            self.selected_id = module_id
        else:
            self.view_id = None
            self.selected_id = "core"
        self.update()

    def _tick(self) -> None:
        if self.low_cpu or not self.isVisible():
            return
        self._t += 0.04
        if self._drag_pos is None:
            self._yaw += 0.004
        if self._pulse_edge is not None and time.monotonic() - self._pulse_edge[2] > 0.9:
            self._pulse_edge = None
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.position()
            self._drag_moved = 0.0

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is None:
            return
        delta = event.position() - self._drag_pos
        self._drag_moved += abs(delta.x()) + abs(delta.y())
        self._yaw += delta.x() * 0.008
        self._pitch = max(0.15, min(1.35, self._pitch + delta.y() * 0.006))
        self._drag_pos = event.position()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_moved < 6.0:
            pos = event.position()
            for cx, cy, rad, target_id, sub_idx in reversed(self._hit_targets):
                if math.hypot(pos.x() - cx, pos.y() - cy) <= rad + 8.0:
                    if sub_idx is not None and callable(self._on_pick_sub):
                        self._on_pick_sub(MODULES_BY_ID[target_id], sub_idx)
                    elif callable(self._on_pick):
                        self._on_pick(target_id)
                    break
        self._drag_pos = None

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self._zoom = max(0.55, min(2.0, self._zoom + (0.08 if delta > 0 else -0.08)))
            self.update()
            event.accept()

    def _orbit_positions(self, cx: float, cy: float, base_r: float) -> dict[str, tuple[float, float]]:
        tilt = 0.35 + 0.65 * (self._pitch / 1.35)
        positions: dict[str, tuple[float, float]] = {"core": (cx, cy)}
        for ring in (1, 2, 3):
            ring_mods = [m for m in MODULES if m["r"] == ring]
            radius = base_r * {1: 0.36, 2: 0.62, 3: 0.90}[ring] * self._zoom
            speed = {1: 0.35, 2: -0.22, 3: 0.14}[ring]
            for idx, mod in enumerate(ring_mods):
                ang = (2 * math.pi * idx / max(1, len(ring_mods))) + self._yaw + self._t * speed
                px = cx + math.cos(ang) * radius
                py = cy + math.sin(ang) * radius * tilt
                positions[mod["id"]] = (px, py)
        return positions

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            self._hit_targets.clear()

            if self.low_cpu and self._safe_pixmap is not None and not self._safe_pixmap.isNull():
                avail_w = max(32, w - 16)
                avail_h = max(32, h - 16)
                scaled = self._safe_pixmap.scaled(
                    avail_w,
                    avail_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                px = (w - scaled.width()) // 2
                py = (h - scaled.height()) // 2
                painter.drawPixmap(px, py, scaled)
                painter.setPen(QColor("#7aa5b6"))
                painter.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                painter.drawText(12, 20, "2D SAFE · J.A.R.V.I.S")
                return

            cx, cy = w / 2.0, h / 2.0
            base_r = min(w, h) * 0.44
            tilt = 0.35 + 0.65 * (self._pitch / 1.35)

            # Floor radar circles
            painter.setPen(QPen(QColor(0, 212, 255, 26), 1.0))
            for frac in (0.3, 0.55, 0.85, 1.05):
                rr = base_r * frac * self._zoom
                painter.drawEllipse(QPointF(cx, cy), rr, rr * tilt)

            if self.view_id and self.view_id in MODULES_BY_ID:
                self._paint_subsystem(painter, cx, cy, base_r, tilt)
                return

            positions = self._orbit_positions(cx, cy, base_r)

            # Dependency lines from core & linked nodes
            linked = set(DEPENDENCIES_MAP.get(self.selected_id, []))
            for mod in MODULES:
                if mod["id"] == "core":
                    continue
                px, py = positions[mod["id"]]
                is_sel = mod["id"] == self.selected_id
                is_link = mod["id"] in linked
                col = QColor("#ff6b00") if is_sel else QColor("#ffffff") if is_link else QColor(0, 212, 255, 45)
                painter.setPen(QPen(col, 1.6 if (is_sel or is_link) else 0.9))
                painter.drawLine(QPointF(cx, cy), QPointF(px, py))

            # Animated scenario pulse
            if self._pulse_edge is not None:
                src, dst, started = self._pulse_edge
                t = min(1.0, (time.monotonic() - started) / 0.9)
                sx, sy = positions.get(src, (cx, cy))
                dx, dy = positions.get(dst, (cx, cy))
                px = sx + (dx - sx) * t
                py = sy + (dy - sy) * t - math.sin(t * math.pi) * 26.0
                painter.setBrush(QColor("#ff6b00"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(px, py), 6.0, 6.0)

            # Central JARVIS core
            core_r = 18.0 + 4.0 * max(0.0, self._amp - 0.2) + 1.5 * math.sin(self._t * 2.5)
            painter.setBrush(QColor(0, 212, 255, 55))
            painter.setPen(QPen(QColor("#00d4ff"), 2.0))
            painter.drawEllipse(QPointF(cx, cy), core_r + 6, core_r + 6)
            painter.setBrush(QColor("#00d4ff"))
            painter.drawEllipse(QPointF(cx, cy), core_r * 0.58, core_r * 0.58)
            self._hit_targets.append((cx, cy, core_r + 6, "core", None))

            # Planets + labels
            painter.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            for mod in MODULES:
                if mod["id"] == "core":
                    continue
                px, py = positions[mod["id"]]
                is_sel = mod["id"] == self.selected_id
                is_link = mod["id"] in linked
                rad = {1: 11.0, 2: 9.0, 3: 7.5}[mod["r"]]
                col = QColor(mod["color1"])
                if mod.get("g"):
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(col, 1.4, Qt.PenStyle.DashLine))
                else:
                    painter.setBrush(col)
                    painter.setPen(QPen(QColor("#ff6b00") if is_sel else QColor("#ffffff") if is_link else QColor("#00d4ff"), 2.0 if is_sel else 1.2))
                painter.drawEllipse(QPointF(px, py), rad, rad)
                if is_sel:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#ff6b00"), 2.0))
                    painter.drawEllipse(QPointF(px, py), rad + 5.0, rad + 5.0)
                self._hit_targets.append((px, py, rad, mod["id"], None))

                label_col = QColor("#ff6b00") if is_sel else QColor("#8ffcff")
                painter.setPen(label_col)
                painter.drawText(
                    int(px + rad + 5),
                    int(py + 4),
                    f"#{mod['rk']} {mod['nm']}",
                )
        finally:
            painter.end()

    def _paint_subsystem(self, painter: QPainter, cx: float, cy: float, base_r: float, tilt: float) -> None:
        mod = MODULES_BY_ID[self.view_id or "core"]
        col = QColor(mod["color1"])
        painter.setBrush(col)
        painter.setPen(QPen(QColor("#ffffff"), 2.0))
        painter.drawEllipse(QPointF(cx, cy), 18.0, 18.0)
        painter.setPen(QColor("#8ffcff"))
        painter.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        painter.drawText(int(cx + 24), int(cy + 4), mod["nm"])
        self._hit_targets.append((cx, cy, 20.0, mod["id"], None))

        subs = mod.get("m", [])
        painter.setFont(QFont("Courier New", 8))
        for idx, txt in enumerate(subs):
            rr = base_r * (0.35 + idx * 0.24) * self._zoom
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(0, 212, 255, 65), 1.0))
            painter.drawEllipse(QPointF(cx, cy), rr, rr * tilt)
            ang = idx * 2.1 + self._yaw + self._t * (0.3 / (1 + idx * 0.35))
            sx = cx + math.cos(ang) * rr
            sy = cy + math.sin(ang) * rr * tilt
            painter.setBrush(QColor(mod["color2"]))
            painter.setPen(QPen(QColor("#00d4ff"), 1.5))
            painter.drawEllipse(QPointF(sx, sy), 9.0, 9.0)
            painter.setPen(QColor("#8ffcff"))
            short = txt if len(txt) <= 32 else txt[:30] + "…"
            painter.drawText(int(sx + 14), int(sy + 4), short)
            self._hit_targets.append((sx, sy, 10.0, mod["id"], idx))


class NativeJarvisHud(QWidget):
    """Hybrid-capable HUD: PyQt6 native chrome with optional HTML5 holographic center."""

    def __init__(
        self,
        *,
        on_send_text: Callable[[str], None] | None = None,
        on_system_action: Callable[[str], None] | None = None,
        symbiosis_provider: Callable[[], dict[str, Any] | None] | None = None,
        use_html_center: bool | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_send_text = on_send_text
        self._on_system_action = on_system_action
        self._symbiosis_provider = symbiosis_provider
        self._scale_pct = 100
        self._tour_active = False
        self._tour_index = 0
        self._scenario_steps: list[tuple[str, str]] = []
        self._scenario_idx = 0
        self._scenario_name = ""
        self._pending_audio_level = 0.0
        self._last_flushed_audio_level = -1.0
        self._holo_opacity = 0.95
        self._chat_channel = "cockpit"
        self._last_chat_sig: dict[str, tuple[str, str]] = {}
        enable_html = use_hybrid_html_center() if use_html_center is None else bool(use_html_center)
        self.html_center: HybridHtmlCenterView | None = None

        self.setObjectName("NativeJarvisHud")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAcceptDrops(True)
        self._bg_phase = 0.0
        self._bg_particles = [
            (
                ((i * 73 + 19) % 100) / 100.0,
                ((i * 41 + 13) % 100) / 100.0,
                0.015 + (i % 4) * 0.008,
                1.0 + (i % 3) * 0.65,
                40 + (i % 5) * 18,
            )
            for i in range(42)
        ]
        self.setStyleSheet(
            """
            QWidget#NativeJarvisHud { background: transparent; color: #E2E8F0; }
            QFrame.HudCard {
                background: rgba(8, 20, 34, 198);
                border: 1px solid rgba(56, 189, 248, 105);
                border-radius: 6px;
            }
            QPushButton {
                background: rgba(12, 26, 44, 202); color: #7DD3FC;
                border: 1px solid rgba(56, 189, 248, 125); border-radius: 4px;
                padding: 4px 9px; font-family: 'Consolas', monospace; font-size: 10.5px; font-weight: bold;
            }
            QPushButton:hover { border-color: #7DD3FC; background: rgba(30, 58, 95, 225); color: #F8FAFC; }
            QPushButton:checked { background: #38BDF8; color: #0A111A; border-color: #7DD3FC; }
            QListWidget, QTextBrowser, QLineEdit, QComboBox {
                background: rgba(8, 18, 30, 205); color: #E2E8F0;
                border: 1px solid rgba(56, 189, 248, 115); border-radius: 4px;
                font-family: 'Consolas', monospace; font-size: 11.5px;
            }
            QTabWidget::pane { border: 1px solid rgba(56, 189, 248, 115); background: rgba(8, 18, 30, 198); }
            QTabBar::tab {
                background: rgba(12, 26, 44, 195); color: #94A3B8; padding: 5px 9px;
                border: 1px solid rgba(56, 189, 248, 95); font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold;
            }
            QTabBar::tab:selected { background: rgba(14, 42, 72, 220); color: #7DD3FC; border-color: #38BDF8; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Top header bar + restore pill
        self._restore_btn = QPushButton("MOSTRA HUD")
        self._restore_btn.hide()
        self._restore_btn.clicked.connect(lambda: self.set_hud_visible(True))
        root.addWidget(self._restore_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self._header_frame = self._build_header()
        self._header_frame.hide()
        root.addWidget(self._header_frame)

        # Unified single holographic shell header (title + timeline + clock + 3-page navigation)
        shell_hdr = QFrame()
        shell_hdr.setObjectName("UnifiedShellHeader")
        shell_hdr.setStyleSheet(
            "QFrame#UnifiedShellHeader { background: rgba(8, 20, 34, 205); "
            "border: 1px solid rgba(56, 189, 248, 135); border-radius: 8px; }"
        )
        shell_lay = QVBoxLayout(shell_hdr)
        shell_lay.setContentsMargins(10, 6, 10, 6)
        shell_lay.setSpacing(6)

        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(10)
        self.brand_header = JarvisBrandHeader()
        self.top_timeline = TopTimelineBar()
        self.clock_widget = DigitalClockWidget()
        top_bar.addWidget(self.brand_header)
        top_bar.addWidget(self.top_timeline, stretch=1)
        top_bar.addWidget(self.clock_widget)
        shell_lay.addLayout(top_bar)

        # Compact holographic 3-page navigation bar (Cockpit | Lavagna Studio | Laboratorio IDE)
        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(6)
        self._page_nav_buttons: dict[str, QPushButton] = {}
        for page_key, page_label in (
            ("cockpit", "01 · COCKPIT"),
            ("whiteboard", "02 · LAVAGNA STUDIO"),
            ("lab", "03 · LABORATORIO IDE"),
        ):
            pbtn = QPushButton(page_label)
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            pbtn.clicked.connect(lambda _c=False, pk=page_key: self.set_active_page(pk))
            nav_row.addWidget(pbtn)
            self._page_nav_buttons[page_key] = pbtn
        nav_row.addStretch(1)
        self._holo_btn = QPushButton("◈ HOLO 95%")
        self._holo_btn.setToolTip("Cambia trasparenza schermo olografico (95% / 90% / 84% / 100%)")
        self._holo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._holo_btn.setStyleSheet(
            "QPushButton { background: rgba(12, 26, 44, 205); color: #7DD3FC; "
            "border: 1px solid rgba(56, 189, 248, 130); border-radius: 4px; "
            "padding: 2px 9px; font-family: 'Consolas', monospace; font-size: 9px; font-weight: bold; } "
            "QPushButton:hover { border-color: #7DD3FC; background: rgba(30, 58, 95, 225); color: #F8FAFC; }"
        )
        self._holo_btn.clicked.connect(self.cycle_holo_opacity)
        nav_row.addWidget(self._holo_btn)

        drop_hint = QLabel("HOLO // DRAG & DROP")
        drop_hint.setStyleSheet(
            "color: #7DD3FC; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        nav_row.addWidget(drop_hint)
        shell_lay.addLayout(nav_row)
        root.addWidget(shell_hdr)

        # Middle HUD wrapped inside a transparent Cockpit page so robotic pulses show across background
        self._cockpit_page = QWidget()
        self._cockpit_page.setObjectName("CockpitPage")
        self._cockpit_page.setStyleSheet("QWidget#CockpitPage { background: transparent; border: 0; }")
        mid = QHBoxLayout(self._cockpit_page)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(8)

        self._left_panel = self._build_left_panel()
        self._left_panel.setFixedWidth(250)
        self._left_panel.hide()
        mid.addWidget(self._left_panel)

        # Left cockpit column: 4 mini rings + Wi-Fi Radar + System Bars + Live Log
        self._cockpit_left = QWidget()
        self._cockpit_left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._cockpit_left.setStyleSheet(
            "background: rgba(8, 20, 34, 196); border: 1px solid rgba(56, 189, 248, 115); border-radius: 8px;"
        )
        self._cockpit_left.setFixedWidth(236)
        left_cockpit_lay = QVBoxLayout(self._cockpit_left)
        left_cockpit_lay.setContentsMargins(0, 0, 0, 0)
        left_cockpit_lay.setSpacing(6)
        self.mini_rings = MiniTelemetryRings()
        self.wifi_radar = WifiRadarWidget()
        self.system_bars = SystemBarsWidget()
        self.live_log = LiveLogWidget()
        left_cockpit_lay.addWidget(self.mini_rings)
        left_cockpit_lay.addWidget(self.wifi_radar, stretch=3)
        left_cockpit_lay.addWidget(self.system_bars)
        left_cockpit_lay.addWidget(self.live_log, stretch=2)
        mid.addWidget(self._cockpit_left)

        center_col = QVBoxLayout()
        center_col.setSpacing(6)
        self._center_stack = QStackedWidget()
        self._center_stack.setStyleSheet("QStackedWidget { background: transparent; border: 0; }")
        self.orbital = NativeOrbitalCanvas(
            on_pick=lambda mid_id: self.pick(mid_id, open_card=True),
            on_pick_sub=self._pick_subcomponent,
        )
        self._center_stack.addWidget(self.orbital)
        if enable_html:
            self.html_center = HybridHtmlCenterView(
                MODULES,
                DEPENDENCIES_MAP,
                DATA_SECTIONS,
                on_message=self._handle_html_center_message,
                on_fatal_fallback=self._fallback_to_native_center,
            )
            self._center_stack.addWidget(self.html_center)
            self._center_stack.setCurrentWidget(self.html_center)
            self.orbital.stop_timer()
        center_col.addWidget(self._center_stack, stretch=1)
        self._detail_card = self._build_detail_card()
        center_col.addWidget(self._detail_card)
        mid.addLayout(center_col, stretch=1)

        # Right cockpit column: Integrity ring + Weather + Agent Roster + Voice Wave
        self._cockpit_right = QWidget()
        self._cockpit_right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._cockpit_right.setStyleSheet(
            "background: rgba(8, 20, 34, 196); border: 1px solid rgba(56, 189, 248, 115); border-radius: 8px;"
        )
        self._cockpit_right.setFixedWidth(244)
        right_cockpit_lay = QVBoxLayout(self._cockpit_right)
        right_cockpit_lay.setContentsMargins(0, 0, 0, 0)
        right_cockpit_lay.setSpacing(6)
        self.integrity_bar = IntegrityChargeBar()
        self.weather_widget = WeatherHudWidget()
        self.sub_agents = SubAgentsWidget()
        self.voice_wave = VoiceWavePanel()
        right_cockpit_lay.addWidget(self.integrity_bar)
        right_cockpit_lay.addWidget(self.weather_widget)
        right_cockpit_lay.addWidget(self.sub_agents)
        right_cockpit_lay.addStretch(1)
        right_cockpit_lay.addWidget(self.voice_wave)
        mid.addWidget(self._cockpit_right)

        self._right_panel = self._build_right_panel()
        self._right_panel.setFixedWidth(365)
        self._right_panel.hide()
        mid.addWidget(self._right_panel)

        self._page_stack = QStackedWidget()
        self._page_stack.setStyleSheet("QStackedWidget { background: transparent; border: 0; }")
        self.whiteboard_page = NativeStudyWhiteboard(
            on_close=lambda: self.set_active_page("cockpit"),
            on_request_map=self._handle_whiteboard_request,
        )
        self.lab_ide = JarvisLabIdeWidget(on_send_text=self._handle_lab_send)
        self._page_stack.addWidget(self._cockpit_page)
        self._page_stack.addWidget(self.whiteboard_page)
        self._page_stack.addWidget(self.lab_ide)
        self._active_page = "cockpit"
        self.set_active_page("cockpit")
        root.addWidget(self._page_stack, stretch=1)

        # Full-width bottom chat command bar
        self._chat_size_mode = "normal"
        self._chat_panel = self._build_bottom_chat_panel()
        self._apply_chat_size_mode()
        root.addWidget(self._chat_panel)

        # Bottom control bar hidden by default (controls now live in the robotic arc menu)
        self._bar_frame = self._build_bottom_bar()
        self._bar_frame.hide()
        root.addWidget(self._bar_frame)
        self._refresh_center_mode_labels()

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()
        self._update_clock()

        self._tour_timer = QTimer(self)
        self._tour_timer.setInterval(4500)
        self._tour_timer.timeout.connect(self._advance_tour)

        self._scenario_timer = QTimer(self)
        self._scenario_timer.setInterval(850)
        self._scenario_timer.timeout.connect(self._advance_scenario)

        self._audio_flush_timer = QTimer(self)
        self._audio_flush_timer.setInterval(50)
        self._audio_flush_timer.timeout.connect(self._flush_audio_level)

        self._bg_timer = QTimer(self)
        self._bg_timer.setInterval(65)
        self._bg_timer.timeout.connect(self._tick_bg)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._bg_timer.start()
        self._audio_flush_timer.start()

        self._prev_net: tuple[float, int] | None = None
        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(2000)
        self._stats_timer.timeout.connect(self._poll_live_stats)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._stats_timer.start()
            QTimer.singleShot(250, self._poll_live_stats)

        self.pick("core", open_card=False)
        self._on_section_changed(0)

    def _poll_live_stats(self) -> None:
        if psutil is None:
            return
        try:
            now = time.monotonic()
            net_rate = 0.0
            try:
                counters = psutil.net_io_counters()
                total_bytes = int(counters.bytes_sent + counters.bytes_recv)
                if self._prev_net is not None:
                    prev_t, prev_b = self._prev_net
                    dt = now - prev_t
                    if dt > 0:
                        net_rate = max(0.0, (total_bytes - prev_b) / dt)
                self._prev_net = (now, total_bytes)
            except Exception:
                pass

            os_label = (
                f"Win{platform.release()}"
                if platform.system() == "Windows"
                else platform.system()
            )
            stats: dict[str, Any] = {
                "cpu": psutil.cpu_percent(interval=None),
                "ram": psutil.virtual_memory().percent,
                "net": net_rate,
                "uptime": max(0.0, time.time() - psutil.boot_time()),
                "processes": len(psutil.pids()),
                "os": os_label,
            }
            self.update_stats(stats)
        except Exception:
            pass

    def _build_header(self) -> QFrame:
        frame = QFrame()
        frame.setProperty("class", "HudCard")
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(10, 6, 10, 6)

        self._title_label = QLabel("JARVIS VII · IRIS (NATIVO)")
        self._title_label.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        self._title_label.setStyleSheet("color: #00d4ff;")
        lay.addWidget(self._title_label)

        self._subtitle_label = QLabel("UI PyQt6 pura · chat, sistemi, metriche e mappa")
        self._subtitle_label.setStyleSheet("color: #7aa5b6; font-size: 11px;")
        lay.addWidget(self._subtitle_label)
        lay.addStretch(1)

        self._dot_left = QPushButton("● Metriche")
        self._dot_left.setCheckable(True)
        self._dot_left.setChecked(False)
        self._dot_left.toggled.connect(self._left_panel_toggle)
        lay.addWidget(self._dot_left)

        self._dot_right = QPushButton("● Pannelli")
        self._dot_right.setCheckable(True)
        self._dot_right.setChecked(False)
        self._dot_right.toggled.connect(self._right_panel_toggle)
        lay.addWidget(self._dot_right)

        self._dot_bar = QPushButton("● Barra")
        self._dot_bar.setCheckable(True)
        self._dot_bar.setChecked(True)
        self._dot_bar.toggled.connect(self._bar_toggle)
        lay.addWidget(self._dot_bar)

        self._clock_label = QLabel("--:--:--")
        self._clock_label.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        self._clock_label.setStyleSheet("color: #00d4ff; min-width: 72px;")
        lay.addWidget(self._clock_label)
        return frame

    def _build_left_panel(self) -> QFrame:
        frame = QFrame()
        frame.setProperty("class", "HudCard")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        grid = QGridLayout()
        grid.setSpacing(4)
        self._gauges: dict[str, NativeCircularGauge] = {}
        for idx, key in enumerate(GAUGE_KEYS):
            g = NativeCircularGauge(key)
            self._gauges[key] = g
            grid.addWidget(g, idx // 4, idx % 4)
        lay.addLayout(grid)

        self._module_list = QListWidget()
        for mod in MODULES:
            prefix = f"{mod['rk']:02d} · "
            item = QListWidgetItem(prefix + mod["nm"])
            item.setData(Qt.ItemDataRole.UserRole, mod["id"])
            self._module_list.addItem(item)
        self._module_list.itemClicked.connect(
            lambda item: self.pick(str(item.data(Qt.ItemDataRole.UserRole)), open_card=True)
        )
        lay.addWidget(self._module_list, stretch=1)
        return frame

    def _build_detail_card(self) -> QFrame:
        card = QFrame()
        card.setProperty("class", "HudCard")
        card.hide()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self._pop_title = QLabel("JARVIS")
        self._pop_title.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self._pop_title.setStyleSheet("color: #00d4ff;")
        self._pop_status = QLabel("")
        self._pop_status.setStyleSheet("color: #ff6b00; font-size: 11px;")
        top.addWidget(self._pop_title)
        top.addWidget(self._pop_status)
        top.addStretch(1)

        self._pop_sys_btn = QPushButton("▶ APRI SISTEMA")
        self._pop_sys_btn.clicked.connect(self._toggle_selected_system)
        top.addWidget(self._pop_sys_btn)

        close_btn = QPushButton("×")
        close_btn.clicked.connect(card.hide)
        top.addWidget(close_btn)
        lay.addLayout(top)

        self._pop_path = QLabel("")
        self._pop_path.setStyleSheet("color: #ff6b00; font-size: 11px;")
        lay.addWidget(self._pop_path)

        self._pop_desc = QLabel("")
        self._pop_desc.setWordWrap(True)
        self._pop_desc.setStyleSheet("color: #e2fbff; font-size: 11px;")
        lay.addWidget(self._pop_desc)

        self._pop_mechs = QLabel("")
        self._pop_mechs.setWordWrap(True)
        self._pop_mechs.setStyleSheet("color: #7aa5b6; font-size: 11px;")
        lay.addWidget(self._pop_mechs)
        return card

    def _build_bottom_chat_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("ChatPanelFrame")
        panel.setProperty("class", "HudCard")
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        panel.setStyleSheet(
            "QFrame#ChatPanelFrame { background: rgba(8, 20, 34, 205); "
            "border: 1px solid rgba(56, 189, 248, 125); border-radius: 8px; }"
        )
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 3, 8, 4)
        lay.setSpacing(3)

        # Micro-header: live status indicator + height cycle + clear
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        self._chat_state_dot = QLabel("●")
        self._chat_state_dot.setStyleSheet("color: #38BDF8; font-size: 9px; border: 0; background: transparent;")
        self._chat_state_label = QLabel("J.A.R.V.I.S. · IDLE")
        self._chat_state_label.setStyleSheet(
            "color: #7DD3FC; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        head_row.addWidget(self._chat_state_dot)
        head_row.addWidget(self._chat_state_label)
        head_row.addStretch(1)

        btn_qss = (
            "QPushButton { background: transparent; color: #94A3B8; border: 0; "
            "border-radius: 2px; padding: 1px 6px; font-family: 'Consolas'; font-size: 9.5px; font-weight: bold; } "
            "QPushButton:hover { color: #F8FAFC; background: #1E3A5F; }"
        )
        self._chat_size_btn = QPushButton("↕ Normale")
        self._chat_size_btn.setToolTip("Cambia altezza chat (Compatta / Normale / Espansa)")
        self._chat_size_btn.setStyleSheet(btn_qss)
        self._chat_size_btn.clicked.connect(self.cycle_chat_size)
        head_row.addWidget(self._chat_size_btn)

        self._chat_clear_btn = QPushButton("⌫")
        self._chat_clear_btn.setToolTip("Pulisci cronologia chat")
        self._chat_clear_btn.setStyleSheet(btn_qss)
        self._chat_clear_btn.clicked.connect(self.clear_chat)
        head_row.addWidget(self._chat_clear_btn)
        lay.addLayout(head_row)

        self._chat_view = QTextBrowser()
        self._chat_view.setOpenExternalLinks(False)
        self._chat_view.setStyleSheet(
            "QTextBrowser { background: rgba(8, 18, 30, 195); border: 1px solid rgba(56, 189, 248, 95); "
            "border-radius: 4px; color: #E2E8F0; "
            "font-family: 'Segoe UI', sans-serif; font-size: 12px; } "
            "QScrollBar:vertical { background: transparent; width: 4px; margin: 2px 0; } "
            "QScrollBar::handle:vertical { background: #38BDF8; border-radius: 2px; min-height: 16px; } "
            "QScrollBar::handle:vertical:hover { background: #7DD3FC; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self._chat_view.viewport().setStyleSheet("background: rgba(8, 18, 30, 195);")
        lay.addWidget(self._chat_view, stretch=1)

        in_row = QHBoxLayout()
        in_row.setSpacing(6)
        self._chat_mic_btn = QPushButton("🎙")
        self._chat_mic_btn.setToolTip("Dettatura offline")
        self._chat_mic_btn.setStyleSheet(
            "QPushButton { background: rgba(12, 26, 44, 205); color: #7DD3FC; "
            "border: 1px solid rgba(56, 189, 248, 125); border-radius: 4px; "
            "padding: 5px 10px; font-size: 12px; } "
            "QPushButton:hover { border-color: #7DD3FC; color: #F8FAFC; background: rgba(30, 58, 95, 225); }"
        )
        self._chat_mic_btn.clicked.connect(lambda: self._dispatch_system_action("dictation"))
        in_row.addWidget(self._chat_mic_btn)

        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Scrivi a J.A.R.V.I.S. o impartisci un comando vocale…")
        self._chat_input.setStyleSheet(
            "QLineEdit { background: rgba(8, 18, 30, 205); color: #F8FAFC; "
            "border: 1px solid rgba(245, 158, 11, 130); border-radius: 4px; "
            "padding: 6px 12px; font-family: 'Segoe UI', sans-serif; font-size: 12px; } "
            "QLineEdit:focus { border: 1px solid #F59E0B; background: rgba(14, 30, 50, 225); }"
        )
        self._chat_input.returnPressed.connect(self._submit_chat)
        in_row.addWidget(self._chat_input, stretch=1)

        self._chat_send = QPushButton("SEND")
        self._chat_send.setToolTip("Invia messaggio")
        self._chat_send.setStyleSheet(
            "QPushButton { background: #121C29; color: #F59E0B; "
            "border: 1px solid #F59E0B; border-radius: 4px; "
            "padding: 6px 16px; font-family: 'Consolas', monospace; font-weight: bold; "
            "font-size: 11px; letter-spacing: 0.08em; } "
            "QPushButton:hover { background: #F59E0B; color: #0A111A; }"
        )
        self._chat_send.clicked.connect(self._submit_chat)
        in_row.addWidget(self._chat_send)
        lay.addLayout(in_row)

        self._task_row_widget = QWidget()
        self._task_row_widget.setStyleSheet("background: transparent; border: 0;")
        foot_row = QHBoxLayout(self._task_row_widget)
        foot_row.setContentsMargins(2, 0, 2, 0)
        foot_row.setSpacing(6)
        self._task_label = QLabel("TaskRunner: 0% - idle")
        self._task_label.setStyleSheet(
            "color: #6a96b5; font-family: 'Consolas'; font-size: 10px; border: 0; background: transparent;"
        )
        foot_row.addWidget(self._task_label)
        self._task_bar = QProgressBar()
        self._task_bar.setRange(0, 100)
        self._task_bar.setValue(0)
        self._task_bar.setTextVisible(False)
        self._task_bar.setFixedHeight(3)
        self._task_bar.setStyleSheet(
            "QProgressBar { background: #05111d; border: 0; border-radius: 1px; } "
            "QProgressBar::chunk { background: #00d4ff; border-radius: 1px; }"
        )
        foot_row.addWidget(self._task_bar, stretch=1)
        self._task_row_widget.hide()
        lay.addWidget(self._task_row_widget)
        return panel

    def _apply_chat_size_mode(self) -> None:
        heights = {"compact": 76, "normal": 124, "expanded": 260}
        labels = {"compact": "↕ Compatta", "normal": "↕ Normale", "expanded": "↕ Espansa"}
        mode = self._chat_size_mode if self._chat_size_mode in heights else "normal"
        self._chat_size_mode = mode
        h = heights[mode]
        self._chat_panel.setMinimumHeight(h)
        self._chat_panel.setMaximumHeight(h)
        self._chat_size_btn.setText(labels[mode])

    def cycle_chat_size(self) -> str:
        """Cycle chat capsule height between compact, normal, and expanded."""
        order = ("compact", "normal", "expanded")
        idx = order.index(self._chat_size_mode) if self._chat_size_mode in order else 1
        self._chat_size_mode = order[(idx + 1) % len(order)]
        self._apply_chat_size_mode()
        return self._chat_size_mode

    def clear_chat(self, channel: str | None = None) -> None:
        """Clear visible messages inside the selected (or active) HUD chat channel."""
        target = str(channel or getattr(self, "_chat_channel", "cockpit") or "cockpit").strip().lower()
        self._last_chat_sig.pop(target, None)
        if target == "lab":
            if hasattr(self, "lab_ide"):
                self.lab_ide.clear_chat()
            return
        if target == "whiteboard":
            if hasattr(self, "whiteboard_page"):
                self.whiteboard_page.set_status_message("Lavagna pronta.")
            return
        self._chat_view.clear()

    def _build_right_panel(self) -> QFrame:
        frame = QFrame()
        frame.setProperty("class", "HudCard")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(6, 6, 6, 6)

        drawer_head = QHBoxLayout()
        drawer_title = QLabel("PANNELLO CONTROLLO")
        drawer_title.setStyleSheet("color: #79c4f2; font-size: 11px; font-weight: bold;")
        drawer_head.addWidget(drawer_title)
        drawer_head.addStretch(1)
        close_drawer_btn = QPushButton("×")
        close_drawer_btn.clicked.connect(lambda: self.open_side_panel(None))
        drawer_head.addWidget(close_drawer_btn)
        lay.addLayout(drawer_head)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        # Tab 1: CHAT shortcut note (live chat lives directly below the central ring)
        chat_tab = QWidget()
        chat_lay = QVBoxLayout(chat_tab)
        chat_lay.setSpacing(8)
        chat_note = QLabel(
            "La chat principale di JARVIS è sempre visibile sotto il cerchio centrale."
        )
        chat_note.setWordWrap(True)
        chat_note.setStyleSheet("color: #c8ebff; font-size: 12px;")
        chat_lay.addWidget(chat_note)
        focus_btn = QPushButton("Vai alla Chat")
        focus_btn.clicked.connect(lambda: self._chat_input.setFocus())
        chat_lay.addWidget(focus_btn)
        chat_lay.addStretch(1)
        self.tabs.addTab(chat_tab, "CHAT")

        # Tab 2: DATI
        dati_tab = QWidget()
        dati_lay = QVBoxLayout(dati_tab)
        self._sec_combo = QComboBox()
        self._sec_combo.addItem("PALETTE HUD")
        for sec in DATA_SECTIONS:
            self._sec_combo.addItem(sec["t"])
        self._sec_combo.currentIndexChanged.connect(self._on_section_changed)
        dati_lay.addWidget(self._sec_combo)

        self._data_view = QTextBrowser()
        dati_lay.addWidget(self._data_view, stretch=1)

        export_btn = QPushButton("Esporta JSON")
        export_btn.clicked.connect(lambda: self.export_data_json())
        dati_lay.addWidget(export_btn)
        self.tabs.addTab(dati_tab, "DATI")

        # Tab 3: SISTEMA
        sys_tab = QWidget()
        sys_lay = QVBoxLayout(sys_tab)
        sys_lay.setSpacing(4)
        self._symbiosis_label = QTextBrowser()
        self._symbiosis_label.setMaximumHeight(95)
        self._symbiosis_label.setPlainText("SIMBIOSI: in attesa dati live")
        sys_lay.addWidget(self._symbiosis_label)

        for action, title, sub, btn_txt in SYSTEM_ACTIONS:
            row = QHBoxLayout()
            lbl = QLabel(f"{title} ({sub})")
            lbl.setStyleSheet("color: #8ffcff; font-size: 11px;")
            row.addWidget(lbl, stretch=1)
            btn = QPushButton(btn_txt)
            btn.clicked.connect(lambda _checked=False, a=action: self._dispatch_system_action(a))
            row.addWidget(btn)
            sys_lay.addLayout(row)
        sys_lay.addStretch(1)
        self.tabs.addTab(sys_tab, "SISTEMA")

        # Tab 4: PLUGINS & CONNECTIONS
        plug_tab = QWidget()
        plug_lay = QVBoxLayout(plug_tab)
        conn_btn = QPushButton("Integrazioni (Google, GitHub…) · Apri")
        conn_btn.clicked.connect(lambda: self._dispatch_system_action("connections"))
        plug_lay.addWidget(conn_btn)
        self._plugins_view = QTextBrowser()
        self._plugins_view.setPlainText("Nessun plugin sincronizzato.")
        plug_lay.addWidget(self._plugins_view, stretch=1)
        self.tabs.addTab(plug_tab, "PLUGINS & CONNECTIONS")

        return frame

    def _build_bottom_bar(self) -> QFrame:
        frame = QFrame()
        frame.setProperty("class", "HudCard")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(8)

        # Left nav & scenario buttons
        left_col = QVBoxLayout()
        nav_row = QHBoxLayout()
        btn_home = QPushButton("◄ JARVIS")
        btn_home.clicked.connect(lambda: self.open_system(None))
        btn_sys = QPushButton("SISTEMI")
        btn_sys.clicked.connect(lambda: self.pick("core", open_card=True))
        self._tour_btn = QPushButton("TOUR")
        self._tour_btn.clicked.connect(self.toggle_tour)
        nav_row.addWidget(btn_home)
        nav_row.addWidget(btn_sys)
        nav_row.addWidget(self._tour_btn)
        left_col.addLayout(nav_row)

        scen_row = QHBoxLayout()
        for name in SCENARIOS:
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, s=name: self.run_scenario(s))
            scen_row.addWidget(b)
        left_col.addLayout(scen_row)
        lay.addLayout(left_col)

        # Center status log
        mid_col = QVBoxLayout()
        self._chips_label = QLabel("")
        self._chips_label.setStyleSheet("color: #00d4ff; font-size: 11px;")
        self._log_label = QLabel("Sistemi online (UI PyQt6 nativa). Clicca un pianeta o avvia uno scenario.")
        self._log_label.setStyleSheet("color: #7aa5b6; font-size: 11px;")
        mid_col.addWidget(self._chips_label)
        mid_col.addWidget(self._log_label)
        lay.addLayout(mid_col, stretch=1)

        # Waveform
        self.waveform = NativeWaveformWidget()
        lay.addWidget(self.waveform)

        # View controls
        ctl_col = QVBoxLayout()
        ctl_row = QHBoxLayout()
        self._top_btn = QPushButton("⬇ ALTO")
        self._top_btn.setCheckable(True)
        self._top_btn.clicked.connect(lambda: self.handle_command("top_view"))
        self._low_cpu_btn = QPushButton("⚡ 2D SAFE")
        self._low_cpu_btn.setCheckable(True)
        self._low_cpu_btn.toggled.connect(self._on_low_cpu_toggled)
        hide_btn = QPushButton("HUD OFF")
        hide_btn.clicked.connect(lambda: self.set_hud_visible(False))
        ctl_row.addWidget(self._top_btn)
        ctl_row.addWidget(self._low_cpu_btn)
        ctl_row.addWidget(hide_btn)
        ctl_col.addLayout(ctl_row)

        scale_row = QHBoxLayout()
        scale_lbl = QLabel("Layout")
        scale_lbl.setStyleSheet("color: #7aa5b6; font-size: 10px;")
        self._scale_slider = QSlider(Qt.Orientation.Horizontal)
        self._scale_slider.setRange(60, 140)
        self._scale_slider.setValue(100)
        self._scale_slider.setFixedWidth(90)
        self._scale_slider.valueChanged.connect(self._on_scale_changed)
        scale_row.addWidget(scale_lbl)
        scale_row.addWidget(self._scale_slider)
        ctl_col.addLayout(scale_row)
        lay.addLayout(ctl_col)
        return frame

    @property
    def is_html_center_active(self) -> bool:
        """Return True when the HTML5 holographic center stage is currently displayed."""
        return (
            self.html_center is not None
            and self._center_stack.currentWidget() is self.html_center
        )

    def _refresh_center_mode_labels(self) -> None:
        if self.is_html_center_active:
            self._title_label.setText("JARVIS VII · IRIS (IBRIDO)")
            self._subtitle_label.setText(
                "Centro grafico HTML5 · pannelli, chat e controlli PyQt6 nativi"
            )
        else:
            self._title_label.setText("JARVIS VII · IRIS (NATIVO)")
            self._subtitle_label.setText(
                "UI PyQt6 pura · chat, sistemi, metriche e mappa"
            )

    def _on_low_cpu_toggled(self, checked: bool) -> None:
        self.orbital.set_low_cpu(checked)
        if self.html_center is not None:
            if checked:
                self.html_center.set_paused(True)
                self._center_stack.setCurrentWidget(self.orbital)
                self.orbital.update()
            else:
                self.orbital.stop_timer()
                self._center_stack.setCurrentWidget(self.html_center)
                self.html_center.set_paused(False)
        self._refresh_center_mode_labels()

    def _fallback_to_native_center(self) -> None:
        self._center_stack.setCurrentWidget(self.orbital)
        if not self._low_cpu_btn.isChecked() and not self.orbital._timer.isActive():
            self.orbital._timer.start()
        self._refresh_center_mode_labels()
        self._log_label.setText(
            "Centro HTML5 riavviato troppo spesso: attivo fallback PyQt6 nativo."
        )

    def open_side_panel(self, panel_id: str | None) -> None:
        """Open, switch, or toggle the side drawer for ``dati``, ``sistema``, or ``plugins``."""
        mapping = {"chat": 0, "dati": 1, "sistema": 2, "plugins": 3}
        key = str(panel_id or "").strip().lower()
        if not key or key not in mapping:
            self._right_panel.setVisible(False)
            self._dot_right.blockSignals(True)
            self._dot_right.setChecked(False)
            self._dot_right.blockSignals(False)
            if self.html_center is not None:
                self.html_center.set_active_panel(None)
            return

        target_idx = mapping[key]
        if not self._right_panel.isHidden() and self.tabs.currentIndex() == target_idx:
            self.open_side_panel(None)
            return
        self.tabs.setCurrentIndex(target_idx)
        self._right_panel.setVisible(True)
        self._dot_right.blockSignals(True)
        self._dot_right.setChecked(True)
        self._dot_right.blockSignals(False)
        if self.html_center is not None:
            self.html_center.set_active_panel(key)

    def _handle_html_center_message(self, payload: dict[str, Any]) -> None:
        kind = str(payload.get("type", "")).strip()
        if kind == "open_panel":
            self.open_side_panel(str(payload.get("panel") or ""))
            return
        if kind == "export_json":
            self.export_data_json()
            return
        if kind == "system_action":
            action = str(payload.get("action") or "").strip().lower()
            if action == "toggle_2d_safe":
                self._low_cpu_btn.click()
            elif action:
                self._dispatch_system_action(action)
            return
        if kind == "pick":
            mid = payload.get("id")
            if mid:
                self.pick(str(mid), open_card=True)
            return
        if kind == "pick_sub":
            mid = str(payload.get("id") or "")
            mod = MODULES_BY_ID.get(mid)
            idx = payload.get("index")
            if mod is not None and isinstance(idx, int) and not isinstance(idx, bool):
                self._pick_subcomponent(mod, idx)
            return
        if kind == "open_system":
            mid = payload.get("id")
            self.open_system(str(mid) if mid else None)

    # ── Toggles & Updates ────────────────────────────────────────────────────

    def _left_panel_toggle(self, visible: bool) -> None:
        self._left_panel.setVisible(visible)

    def _right_panel_toggle(self, visible: bool) -> None:
        self._right_panel.setVisible(visible)
        if not visible and self.html_center is not None:
            self.html_center.set_active_panel(None)

    def _bar_toggle(self, visible: bool) -> None:
        self._bar_frame.setVisible(visible)

    def set_hud_visible(self, visible: bool) -> None:
        for w in (self._header_frame, self._chat_panel, self._bar_frame):
            w.setVisible(visible)
        if not visible:
            self._left_panel.setVisible(False)
            self._right_panel.setVisible(False)
        self._restore_btn.setVisible(not visible)
        if self.html_center is not None:
            self.html_center.set_paused(not visible or self._low_cpu_btn.isChecked())

    def _on_scale_changed(self, value: int) -> None:
        self._scale_pct = max(60, min(140, int(value)))
        self._left_panel.setFixedWidth(round(250 * self._scale_pct / 100))
        self._right_panel.setFixedWidth(round(365 * self._scale_pct / 100))

    def _update_clock(self) -> None:
        self._clock_label.setText(time.strftime("%H:%M:%S"))

    def _submit_chat(self) -> None:
        text = self._chat_input.text().strip()
        if not text:
            return
        self._chat_input.clear()
        self._chat_channel = "cockpit"
        self.append_chat("user", text, channel="cockpit")
        if callable(self._on_send_text):
            self._on_send_text(text)

    def cycle_holo_opacity(self) -> float:
        """Cycle subtle smoked-glass holographic opacity across 95%, 90%, 84%, and 100%."""
        levels = (0.95, 0.90, 0.84, 1.0)
        cur = round(float(getattr(self, "_holo_opacity", 0.95)), 2)
        idx = levels.index(cur) if cur in levels else 0
        nxt = levels[(idx + 1) % len(levels)]
        self._holo_opacity = nxt
        if hasattr(self, "_holo_btn"):
            self._holo_btn.setText(f"◈ HOLO {int(round(nxt * 100))}%")
        win = self.window()
        if win is not None and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            win.setWindowOpacity(nxt)
        return nxt

    def _dispatch_system_action(self, action: str) -> None:
        if callable(self._on_system_action):
            self._on_system_action(action)
        elif action == "whiteboard":
            self.set_active_page("whiteboard")
        elif action == "lab":
            self.set_active_page("lab")

    def set_active_page(self, page: str) -> str:
        """Switch HUD page cleanly between 'cockpit', 'whiteboard', and 'lab'."""
        key = str(page or "cockpit").strip().lower()
        mapping = {
            "cockpit": self._cockpit_page,
            "whiteboard": self.whiteboard_page,
            "lab": self.lab_ide,
        }
        if key not in mapping:
            key = "cockpit"
        self._active_page = key
        self._chat_channel = key
        if key == "whiteboard":
            self.whiteboard_page.ensure_default_page()
        self._page_stack.setCurrentWidget(mapping[key])
        if hasattr(self, "_chat_panel"):
            self._chat_panel.setVisible(key != "lab")
        for pkey, btn in self._page_nav_buttons.items():
            if pkey == key:
                btn.setStyleSheet(
                    "QPushButton { background: rgba(14, 42, 72, 220); color: #7DD3FC; "
                    "border: 1px solid #38BDF8; border-radius: 4px; "
                    "padding: 3px 12px; font-family: 'Consolas', monospace; "
                    "font-size: 9.5px; font-weight: bold; letter-spacing: 0.08em; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background: rgba(12, 26, 44, 195); color: #94A3B8; "
                    "border: 1px solid rgba(56, 189, 248, 80); border-radius: 4px; "
                    "padding: 3px 12px; font-family: 'Consolas', monospace; "
                    "font-size: 9.5px; font-weight: bold; letter-spacing: 0.08em; } "
                    "QPushButton:hover { color: #F8FAFC; border-color: #7DD3FC; }"
                )
        self.update()
        return key

    def _handle_whiteboard_request(self, map_type: str, topic: str) -> None:
        self._chat_channel = "whiteboard"
        prompt = (
            f"Crea e mostra subito sulla lavagna studio una '{map_type}' dettagliata "
            f"sull'argomento '{topic}' usando lo strumento study_whiteboard."
        )
        self.append_chat("system", f"Generazione {map_type} · {topic} in corso…", channel="whiteboard")
        if callable(self._on_send_text):
            self._on_send_text(prompt)

    def _handle_lab_send(self, prompt: str) -> None:
        self._chat_channel = "lab"
        files = self.lab_ide.imported_paths() if hasattr(self, "lab_ide") else []
        raw_head = str(prompt or "").strip().splitlines()[0][:200] if str(prompt or "").strip() else ""
        if files and "Contesto decodificato dal Laboratorio IDE" in str(prompt or ""):
            preview = ", ".join(p.name for p in files[:3])
            if len(files) > 3:
                preview += f" +{len(files) - 3}"
            self.append_chat("user", f"{raw_head}\n[{preview}]", channel="lab")
        else:
            self.append_chat("user", str(prompt or "").strip()[:240], channel="lab")
        if callable(self._on_send_text):
            self._on_send_text(prompt)

    def dragEnterEvent(self, event) -> None:
        mime = event.mimeData()
        if mime is not None and mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if mime is not None and mime.hasUrls():
            paths = [
                Path(u.toLocalFile())
                for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile() and Path(u.toLocalFile()).exists()
            ]
            if paths and hasattr(self, "lab_ide"):
                self.lab_ide.import_files(paths)
                self.set_active_page("lab")
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def _tick_bg(self) -> None:
        self._bg_phase = (self._bg_phase + 0.018) % 1.0
        if self._active_page == "cockpit":
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            w, h = self.width(), self.height()
            grad = QRadialGradient(w * 0.5, h * 0.45, max(w, h) * 0.65)
            grad.setColorAt(0.0, QColor("#061829"))
            grad.setColorAt(0.55, QColor("#04101C"))
            grad.setColorAt(1.0, QColor("#030B14"))
            painter.fillRect(0, 0, w, h, grad)

            # Holographic coordinate grid + horizontal scanlines across all 3 pages
            painter.setPen(QPen(QColor(56, 189, 248, 16), 1.0))
            for gx in range(0, w, 48):
                painter.drawLine(gx, 0, gx, h)
            for gy in range(0, h, 48):
                painter.drawLine(0, gy, w, gy)
            painter.setPen(QPen(QColor(125, 211, 252, 8), 1.0))
            for sy in range(0, h, 6):
                painter.drawLine(0, sy, w, sy)

            # Holographic targeting corner brackets
            painter.setPen(QPen(QColor(56, 189, 248, 165), 1.8))
            blen = 22
            for (cx_b, cy_b, dx, dy) in ((6, 6, 1, 1), (w - 6, 6, -1, 1), (6, h - 6, 1, -1), (w - 6, h - 6, -1, -1)):
                painter.drawLine(cx_b, cy_b, cx_b + dx * blen, cy_b)
                painter.drawLine(cx_b, cy_b, cx_b, cy_b + dy * blen)

            if getattr(self, "_active_page", "cockpit") != "cockpit":
                return

            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            phase = getattr(self, "_bg_phase", 0.0)

            # Vivid electric-blue & bright-cyan ambient particles across cockpit background
            painter.setPen(Qt.PenStyle.NoPen)
            for idx, (fx, fy, speed, rad, alpha) in enumerate(getattr(self, "_bg_particles", ())):
                px = ((fx + phase * speed * (1 if idx % 2 == 0 else -1)) % 1.0) * w
                py = ((fy + math.sin(phase * math.pi * 2.0 + idx) * 0.014) % 1.0) * h
                boost = min(220, alpha + 55)
                if idx % 3 == 0:
                    painter.setBrush(QColor(0, 128, 255, boost))
                else:
                    painter.setBrush(QColor(0, 229, 255, boost))
                painter.drawEllipse(QPointF(px, py), rad * 1.15, rad * 1.15)

            # Interconnected electric-blue / bright-cyan robotic circuit bus & cross-links
            cx, cy = w * 0.5, h * 0.46
            left_x = 236.0
            right_x = max(left_x + 80.0, w - 244.0)
            anchors = (
                (left_x, h * 0.17, 0.42),
                (left_x, h * 0.34, 0.50),
                (left_x, h * 0.54, 0.58),
                (left_x, h * 0.74, 0.46),
                (right_x, h * 0.17, 0.42),
                (right_x, h * 0.34, 0.50),
                (right_x, h * 0.54, 0.58),
                (right_x, h * 0.74, 0.46),
            )
            elbows = [QPointF(cx + (tx - cx) * elbow_frac, ty) for tx, ty, elbow_frac in anchors]
            wires: list[tuple[QPointF, QPointF, QPointF]] = [
                (QPointF(cx, cy), elbows[i], QPointF(tx, ty))
                for i, (tx, ty, _elbow_frac) in enumerate(anchors)
            ]
            # Vertical bus rails & diagonal cross-bridges linking elbows to each other
            for side_base in (0, 4):
                for j in range(3):
                    a = elbows[side_base + j]
                    b = elbows[side_base + j + 1]
                    mid = QPointF((a.x() + b.x()) * 0.5, (a.y() + b.y()) * 0.5)
                    wires.append((a, mid, b))
            # Top and bottom cross-bridges linking left & right circuit networks
            wires.append((elbows[0], QPointF(cx, h * 0.11), elbows[4]))
            wires.append((elbows[3], QPointF(cx, h * 0.80), elbows[7]))

            for idx, (p0, p1, p2) in enumerate(wires):
                # Outer vivid electric-blue glow + bright-cyan core conductor
                painter.setPen(QPen(QColor(0, 119, 255, 68), 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(p0, p1)
                painter.drawLine(p1, p2)
                painter.setPen(QPen(QColor(0, 229, 255, 118), 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(p0, p1)
                painter.drawLine(p1, p2)

                # Glowing circuit junction nodes
                painter.setPen(Qt.PenStyle.NoPen)
                for node in (p1, p2):
                    painter.setBrush(QColor(0, 119, 255, 95))
                    painter.drawEllipse(node, 4.2, 4.2)
                    painter.setBrush(QColor(0, 229, 255, 225))
                    painter.drawEllipse(node, 1.9, 1.9)

                # Traveling electric pulse along p0 -> p1 -> p2
                t = (phase * 1.45 + idx * 0.095) % 1.0
                if t < 0.52:
                    u = t / 0.52
                    hx = p0.x() + (p1.x() - p0.x()) * u
                    hy = p0.y() + (p1.y() - p0.y()) * u
                    tail_u = max(0.0, u - 0.20)
                    tx0 = p0.x() + (p1.x() - p0.x()) * tail_u
                    ty0 = p0.y() + (p1.y() - p0.y()) * tail_u
                else:
                    u = (t - 0.52) / 0.48
                    hx = p1.x() + (p2.x() - p1.x()) * u
                    hy = p1.y() + (p2.y() - p1.y()) * u
                    tail_u = max(0.0, u - 0.24)
                    tx0 = p1.x() + (p2.x() - p1.x()) * tail_u
                    ty0 = p1.y() + (p2.y() - p1.y()) * tail_u

                painter.setPen(QPen(QColor(0, 128, 255, 145), 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(tx0, ty0), QPointF(hx, hy))
                painter.setPen(QPen(QColor(0, 240, 255, 235), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(tx0, ty0), QPointF(hx, hy))
                painter.setBrush(QColor("#e8faff"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(hx, hy), 2.5, 2.5)
        finally:
            painter.end()
        super().paintEvent(event)

    def _on_section_changed(self, index: int) -> None:
        if index == 0:
            lines = [f"{name}: {hex_val}" for name, hex_val in PALETTE]
            self._data_view.setPlainText("\n".join(lines))
            return
        sec = DATA_SECTIONS[index - 1]
        self._data_view.setPlainText(f"{sec['t']}\n\n" + "\n• ".join(["", *sec["items"]]))

    def export_data_json(self, output_dir: Path | None = None) -> Path:
        target_dir = Path(output_dir) if output_dir else (Path.home() / "Documents" / "Jarvis")
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / "jarvis-hud-data.json"
        payload = {
            "modules": MODULES,
            "scenarios": SCENARIOS,
            "palette": PALETTE,
            "sections": DATA_SECTIONS,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self._log_label.setText(f"Dati esportati in {path}")
        return path

    # ── Navigation & Scenarios ───────────────────────────────────────────────

    def pick(self, module_id: str, *, open_card: bool = True) -> None:
        mod = MODULES_BY_ID.get(module_id)
        if mod is None:
            return
        self.orbital.pick(module_id)
        if self.html_center is not None:
            self.html_center.pick(module_id)
        for row in range(self._module_list.count()):
            item = self._module_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == module_id:
                self._module_list.setCurrentRow(row)
                break
        if not open_card:
            return
        self._pop_title.setText(f"#{mod['rk']} {mod['nm']}" if mod["rk"] else mod["nm"])
        self._pop_status.setText(mod["st"])
        self._pop_path.setText(mod["p"])
        self._pop_desc.setText(mod["d"])
        self._pop_mechs.setText("• " + "\n• ".join(mod["m"]))
        if self.orbital.view_id == module_id:
            self._pop_sys_btn.setText("◄ TORNA A JARVIS")
        else:
            self._pop_sys_btn.setText("◄ TORNA A JARVIS" if module_id == "core" and self.orbital.view_id else f"▶ APRI · {mod['nm']}")
        self._detail_card.show()

    def _pick_subcomponent(self, mod: dict[str, Any], index: int) -> None:
        self._pop_title.setText(f"{mod['nm']} · componente {index + 1}")
        self._pop_status.setText(mod["st"])
        self._pop_path.setText(mod["p"])
        self._pop_desc.setText(mod["m"][index] if 0 <= index < len(mod["m"]) else "")
        self._pop_mechs.setText("◄ Clicca TORNA A JARVIS per vista completa")
        self._pop_sys_btn.setText("◄ TORNA A JARVIS")
        self._detail_card.show()

    def _toggle_selected_system(self) -> None:
        if self.orbital.view_id is not None:
            self.open_system(None)
        elif self.orbital.selected_id != "core":
            self.open_system(self.orbital.selected_id)

    def open_system(self, module_id: str | None) -> None:
        self.orbital.open_system(module_id)
        if self.html_center is not None:
            self.html_center.open_system(module_id)
        if module_id and module_id in MODULES_BY_ID and module_id != "core":
            self._log_label.setText(f"{MODULES_BY_ID[module_id]['nm']} · sistema locale")
            self.pick(module_id, open_card=False)
        else:
            self._log_label.setText("JARVIS · sistema principale")
            self.pick("core", open_card=False)

    def toggle_tour(self) -> None:
        if self._tour_active:
            self._tour_timer.stop()
            self._tour_active = False
            self._tour_btn.setText("TOUR")
            self.open_system(None)
            return
        self._tour_active = True
        self._tour_index = 0
        self._tour_btn.setText("■ STOP")
        self._advance_tour()
        self._tour_timer.start()

    def _advance_tour(self) -> None:
        if self._tour_index >= len(MODULES):
            self.toggle_tour()
            return
        mod = MODULES[self._tour_index]
        self._tour_index += 1
        self.open_system(None if mod["id"] == "core" else mod["id"])
        self.pick(mod["id"], open_card=True)

    def run_scenario(self, name: str) -> None:
        steps = SCENARIOS.get(name)
        if not steps:
            return
        self.open_system(None)
        self._scenario_name = name
        self._scenario_steps = list(steps)
        self._scenario_idx = 0
        self._advance_scenario()
        self._scenario_timer.start()

    def _advance_scenario(self) -> None:
        if self._scenario_idx >= len(self._scenario_steps):
            self._scenario_timer.stop()
            self.set_task_progress(100, "done")
            return
        mod_id, desc = self._scenario_steps[self._scenario_idx]
        if self._scenario_idx > 0:
            prev_id = self._scenario_steps[self._scenario_idx - 1][0]
            self.orbital.trigger_pulse(prev_id, mod_id)
            if self.html_center is not None:
                self.html_center.trigger_pulse(prev_id, mod_id)
        chips = [
            f"[{MODULES_BY_ID[mid]['nm']}]" if i == self._scenario_idx else MODULES_BY_ID[mid]["nm"]
            for i, (mid, _) in enumerate(self._scenario_steps)
        ]
        self._chips_label.setText(" → ".join(chips))
        self._log_label.setText(f"{MODULES_BY_ID[mod_id]['nm']} · {desc}")
        pct = round(((self._scenario_idx + 1) / len(self._scenario_steps)) * 100)
        if self._scenario_name == "Task multi-fase":
            self.set_task_progress(pct, "paused" if "pausa" in desc else "running")
        self._scenario_idx += 1

    # ── Runtime / Bridge API ─────────────────────────────────────────────────

    def append_chat(self, role: str, text: str, *, channel: str | None = None) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        target = str(channel or getattr(self, "_chat_channel", "cockpit") or "cockpit").strip().lower()
        sig = (role, clean)
        if self._last_chat_sig.get(target) == sig:
            return
        self._last_chat_sig[target] = sig

        if target == "lab":
            if hasattr(self, "lab_ide"):
                self.lab_ide.append_chat(role, clean)
                if role == "system":
                    self.lab_ide.append_console_log(clean)
            return

        if target == "whiteboard":
            if hasattr(self, "whiteboard_page"):
                self.whiteboard_page.set_status_message(clean)
            return

        ts = time.strftime("%H:%M")
        body = _format_chat_html_text(clean)
        if role == "user":
            # User bubble right-aligned with Iron-Man gold accent
            block = (
                "<table width='100%' cellspacing='0' cellpadding='0' style='margin:3px 0;'>"
                "<tr><td width='16%'></td>"
                "<td align='right'>"
                "<table cellspacing='0' cellpadding='7' "
                "style='background:#171108;border-right:3px solid #f5b041;"
                "border-top:1px solid #3a2a12;border-left:1px solid #3a2a12;border-bottom:1px solid #3a2a12;'>"
                "<tr><td>"
                "<span style='font-size:11px;color:#f5b041;font-family:Consolas,monospace;'>"
                "<b>[Tu]</b></span> "
                f"<span style='color:#fff3d6;font-family:Segoe UI,sans-serif;font-size:12.5px;'>{body}</span> "
                f"<span style='font-size:10px;color:#9c7a44;font-family:Consolas,monospace;'>· {ts}</span>"
                "</td></tr></table></td></tr></table>"
            )
        elif role == "system":
            is_err = "ERR" in clean.upper()
            accent = "#ff3355" if is_err else "#ff8c2b"
            bg = "#1b080d" if is_err else "#1a1008"
            block = (
                "<table width='100%' cellspacing='0' cellpadding='0' style='margin:3px 0;'>"
                "<tr><td align='left'>"
                "<table width='96%' cellspacing='0' cellpadding='6' "
                f"style='background:{bg};border-left:3px solid {accent};"
                f"border-top:1px solid {accent};border-right:1px solid #2b161b;border-bottom:1px solid #2b161b;'>"
                "<tr><td>"
                f"<span style='font-size:11px;color:{accent};font-family:Consolas,monospace;'>"
                "<b>[Sistema]</b></span> "
                f"<span style='color:#ffdce3;font-family:Segoe UI,sans-serif;font-size:12px;'>{body}</span> "
                f"<span style='font-size:10px;color:{accent};font-family:Consolas,monospace;'>· {ts}</span>"
                "</td></tr></table></td></tr></table>"
            )
        else:
            # JARVIS bubble left-aligned with electric cyan accent
            block = (
                "<table width='100%' cellspacing='0' cellpadding='0' style='margin:3px 0;'>"
                "<tr><td align='left'>"
                "<table cellspacing='0' cellpadding='7' "
                "style='background:#061829;border-left:3px solid #00d4ff;"
                "border-top:1px solid #164466;border-right:1px solid #164466;border-bottom:1px solid #164466;'>"
                "<tr><td>"
                "<span style='font-size:11px;color:#00d4ff;font-family:Consolas,monospace;'>"
                "<b>[JARVIS]</b></span> "
                f"<span style='color:#d8f2ff;font-family:Segoe UI,sans-serif;font-size:12.5px;'>{body}</span> "
                f"<span style='font-size:10px;color:#6a96b5;font-family:Consolas,monospace;'>· {ts}</span>"
                "</td></tr></table></td><td width='14%'></td></tr></table>"
            )
        self._chat_view.append(block)
        self._chat_view.moveCursor(QTextCursor.MoveOperation.End)
        self._chat_view.ensureCursorVisible()

    def set_task_progress(self, progress: int | float, status: str) -> None:
        pct = max(0, min(100, int(round(progress))))
        status_text = str(status or "idle")
        self._task_label.setText(f"TaskRunner: {pct}% - {status_text}")
        self._task_bar.setValue(pct)
        active = pct > 0 or status_text.strip().casefold() not in {"", "idle"}
        self._task_row_widget.setVisible(active)

    def _apply_audio_level(self, level: float) -> None:
        self._last_flushed_audio_level = level
        self.waveform.set_level(level)
        if hasattr(self, "voice_wave"):
            self.voice_wave.set_level(level)
        amp = max(0.25, level)
        self.orbital.set_amp(amp)
        if self.is_html_center_active and self.html_center is not None:
            self.html_center.set_amp(amp)

    def _flush_audio_level(self) -> None:
        level = self._pending_audio_level
        if abs(level - self._last_flushed_audio_level) >= 0.01 or level > 0.12:
            self._apply_audio_level(level)

    def set_audio_level(self, level: float) -> None:
        """Thread-safe audio level update; marshals off-thread calls via GUI timer."""
        val = max(0.0, min(1.0, float(level)))
        self._pending_audio_level = val
        if QThread.currentThread() is self.thread():
            self._apply_audio_level(val)

    def append_system_log(self, text: str) -> None:
        """Append an event entry into the live log panel and IDE console when active."""
        if hasattr(self, "live_log"):
            self.live_log.append_entry(text)
        if hasattr(self, "lab_ide") and (
            getattr(self, "_chat_channel", "cockpit") == "lab"
            or str(text or "").lstrip().startswith(("ERR:", "SYS:"))
        ):
            self.lab_ide.append_console_log(text)

    def set_dictation_active(self, active: bool) -> None:
        """Update the chat capsule dictation button visual state."""
        is_on = bool(active)
        if not hasattr(self, "_chat_mic_btn"):
            return
        if is_on:
            self._chat_mic_btn.setText("■")
            self._chat_mic_btn.setToolTip("Ferma dettatura")
            self._chat_mic_btn.setStyleSheet(
                "QPushButton { background: #290911; color: #ff3355; border: 1px solid #ff3355; "
                "border-radius: 14px; padding: 5px 10px; font-size: 12px; font-weight: bold; } "
                "QPushButton:hover { background: #3b0d18; color: #ffffff; }"
            )
        else:
            self._chat_mic_btn.setText("🎙")
            self._chat_mic_btn.setToolTip("Dettatura offline")
            self._chat_mic_btn.setStyleSheet(
                "QPushButton { background: #000000; color: #79c4f2; "
                "border: 1px solid rgba(0, 212, 255, 65); border-radius: 2px; "
                "padding: 5px 10px; font-size: 12px; } "
                "QPushButton:hover { border-color: #00e5ff; color: #ffffff; background: #071826; }"
            )

    def set_state(self, state: str) -> None:
        text = str(state or "IDLE").upper()
        self._log_label.setText(f"Stato sistema: {text}")
        if "ERR" in text:
            border, dot_color = "#ff3355", "#ff3355"
        elif "THINK" in text or "PROC" in text:
            border, dot_color = "#f5b041", "#f5b041"
        elif "LISTEN" in text:
            border, dot_color = "#34d399", "#34d399"
        elif "SPEAK" in text:
            border, dot_color = "#00d4ff", "#7af3ff"
        else:
            border, dot_color = "#2b6b96", "#00d4ff"
        self._chat_state_dot.setStyleSheet(
            f"color: {dot_color}; font-size: 11px; border: 0; background: transparent;"
        )
        self._chat_state_label.setStyleSheet(
            f"color: {dot_color}; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        self._chat_state_label.setText(f"JARVIS · {text}")
        self._chat_panel.setStyleSheet(
            "QFrame#ChatPanelFrame { background: #000000; border: 0; } "
            f"QFrame#ChatPanelFrame QLineEdit {{ border: 1px solid {border}; }}"
        )
        if hasattr(self, "voice_wave"):
            self.voice_wave.set_speaking("SPEAK" in text or "LISTEN" in text)
        if hasattr(self, "integrity_bar") and "ERR" in text:
            self.integrity_bar.set_value(
                compute_system_integrity(None, None, has_error=True)
            )
        if self.html_center is not None:
            self.html_center.set_state(text)

    def set_plugins(self, items: list[dict[str, Any]] | list[str]) -> None:
        if not items:
            self._plugins_view.setPlainText("Nessun plugin attivo.")
            return
        lines = []
        for item in items:
            if isinstance(item, dict):
                mark = "✓" if item.get("enabled", True) else "✗"
                lines.append(f"{mark} {item.get('name', 'plugin')}")
            else:
                lines.append(f"• {item}")
        self._plugins_view.setPlainText("\n".join(lines))
        if self.html_center is not None and hasattr(self.html_center, "set_plugins"):
            self.html_center.set_plugins(items)

    def update_stats(self, stats: dict[str, Any], symbiosis: Any = None) -> None:
        s = stats or {}
        self._gauges["CPU"].set_value(s.get("cpu"))
        self._gauges["MEM"].set_value(s.get("ram"))
        net = s.get("net")
        self._gauges["NET"].set_value(
            min(100.0, net / 1_048_576 * 10) if isinstance(net, (int, float)) else None,
            _format_rate(net) if isinstance(net, (int, float)) else "N/D",
        )
        self._gauges["GPU"].set_value(s.get("gpu"))
        temp = s.get("temperature")
        self._gauges["TMP"].set_value(
            temp,
            f"{temp:.0f}°" if isinstance(temp, (int, float)) else "N/D",
        )
        up = s.get("uptime")
        self._gauges["UP"].set_value(
            min(100.0, up / 86400 * 100) if isinstance(up, (int, float)) else None,
            _format_uptime(up) if isinstance(up, (int, float)) else "N/D",
        )
        procs = s.get("processes")
        self._gauges["PROC"].set_value(
            min(100.0, procs / 10) if isinstance(procs, (int, float)) else None,
            str(procs) if isinstance(procs, (int, float)) else "N/D",
        )
        os_name = s.get("os")
        self._gauges["OS"].set_value(100.0 if os_name else None, str(os_name) if os_name else "N/D")
        if symbiosis is not None:
            self._symbiosis_label.setPlainText(json.dumps(symbiosis, indent=2, ensure_ascii=False))
        if self.html_center is not None:
            self.html_center.set_stats(s.get("cpu"), s.get("ram"), s.get("gpu"))
            if hasattr(self.html_center, "set_full_stats"):
                full_metrics = {
                    key: {"pct": g._pct, "text": g._text}
                    for key, g in self._gauges.items()
                }
                self.html_center.set_full_stats(full_metrics)
        integrity = compute_system_integrity(s.get("cpu"), s.get("ram"))
        cpu_i = int(round(s["cpu"])) if isinstance(s.get("cpu"), (int, float)) else 0
        ram_i = int(round(s["ram"])) if isinstance(s.get("ram"), (int, float)) else 0
        net_i = int(round(min(100.0, net / 1_048_576 * 10))) if isinstance(net, (int, float)) else 0
        if hasattr(self, "mini_rings"):
            self.mini_rings.set_values(cpu_i, ram_i, net_i, integrity)
        if hasattr(self, "system_bars"):
            self.system_bars.set_values(max(10, 100 - cpu_i // 2), max(10, 100 - ram_i // 2), integrity)
        if hasattr(self, "integrity_bar"):
            self.integrity_bar.set_value(integrity)
        if hasattr(self, "wifi_radar") and isinstance(net, (int, float)):
            self.wifi_radar.set_net_rate(_format_rate(net))

    def handle_command(self, action: str, **kwargs: Any) -> bool:
        if action == "open_system":
            self.open_system(kwargs.get("id"))
            return True
        if action == "pick" and kwargs.get("id"):
            self.pick(str(kwargs["id"]), open_card=True)
            return True
        if action == "tour":
            self.toggle_tour()
            return True
        if action == "run" and kwargs.get("scenario"):
            self.run_scenario(str(kwargs["scenario"]))
            return True
        if action == "say" and kwargs.get("text"):
            self.append_chat("assistant", str(kwargs["text"]))
            return True
        if action == "set_task":
            self.set_task_progress(kwargs.get("progress", 0), str(kwargs.get("status", "idle")))
            return True
        if action == "map_view":
            self.set_hud_visible(True)
            return True
        if action == "reveal":
            on = kwargs.get("on")
            if on is False:
                self._log_label.setText("Iris · modalità compatta attiva.")
                return True
            self.set_active_page("cockpit")
            self._restore_btn.setVisible(False)
            for panel in (
                getattr(self, "_cockpit_left", None),
                getattr(self, "_cockpit_right", None),
                getattr(self, "_chat_panel", None),
            ):
                if panel is not None:
                    panel.setVisible(True)
            if (
                hasattr(self, "_low_cpu_btn")
                and on is True
                and self._low_cpu_btn.isChecked()
            ):
                self._low_cpu_btn.setChecked(False)
            if self.html_center is not None:
                is_2d_safe = bool(
                    hasattr(self, "_low_cpu_btn") and self._low_cpu_btn.isChecked()
                )
                self.html_center.set_paused(is_2d_safe)
            self.open_system(None)
            self._log_label.setText("Iris · HUD attiva in primo piano.")
            return True
        if action in {"whiteboard", "study_board_open"}:
            self.set_active_page("whiteboard")
            return True
        if action == "lab":
            self.set_active_page("lab")
            return True
        if action == "open_ring":
            ring = kwargs.get("ring")
            section = kwargs.get("section")
            sub_index = kwargs.get("sub_index")
            if self.html_center is not None and hasattr(self.html_center, "open_ring"):
                self.html_center.open_ring(ring, section=section, sub_index=sub_index)
            if ring:
                self._log_label.setText(f"Anello aperto: {str(ring).upper()}")
            return True
        if action == "close_ring":
            if self.html_center is not None and hasattr(self.html_center, "close_ring"):
                self.html_center.close_ring()
            self.open_side_panel(None)
            self._log_label.setText("Anelli chiusi.")
            return True
        if action == "zoom":
            if self.html_center is not None and hasattr(self.html_center, "set_zoom"):
                self.html_center.set_zoom(
                    level=kwargs.get("level"),
                    delta=kwargs.get("delta"),
                    reset=bool(kwargs.get("reset", False)),
                )
            return True
        if action == "open_panel":
            panel = str(kwargs.get("panel") or "").strip().lower()
            self.open_side_panel(None if panel in {"", "close", "none"} else panel)
            return True
        if action == "toggle_2d_safe":
            on = kwargs.get("on")
            if isinstance(on, bool):
                self._low_cpu_btn.setChecked(on)
            else:
                self._low_cpu_btn.click()
            return True
        if action == "ring_action":
            target = str(kwargs.get("target") or "").strip().lower()
            if target == "toggle_2d_safe":
                self._low_cpu_btn.click()
                return True
            if target == "export_json":
                self.export_data_json()
                return True
            if target:
                self._dispatch_system_action(target)
                return True
            return False
        if action == "top_view":
            on = self.orbital.set_top_view(kwargs.get("on"))
            self._top_btn.setChecked(on)
            if self.html_center is not None:
                self.html_center.set_top_view(on)
            return True
        return False

    def stop_timers(self) -> None:
        self._clock_timer.stop()
        self._tour_timer.stop()
        self._scenario_timer.stop()
        self._audio_flush_timer.stop()
        self._stats_timer.stop()
        if hasattr(self, "_bg_timer"):
            self._bg_timer.stop()
        if hasattr(self, "clock_widget"):
            self.clock_widget.stop_timers()
        if hasattr(self, "wifi_radar"):
            self.wifi_radar.stop_timers()
        if hasattr(self, "weather_widget"):
            self.weather_widget.stop_timers()
        if hasattr(self, "lab_ide"):
            self.lab_ide.stop_timers()
        self.orbital.stop_timer()
        if self.html_center is not None:
            self.html_center.shutdown()
