"""Mark-LVIII (Mark 58) pure PyQt6 QPainter HUD primitives matching FatihMakes/Mark-LVIII Deck."""

from __future__ import annotations

import contextlib
import math
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QLineF, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class M58:
    """Mark-LVIII Deck color & geometry tokens."""

    BG = "#00060a"
    PANEL = "#010d14"
    PANEL2 = "#02131d"
    BORDER = "#0d3347"
    BORDER_B = "#1a5c7a"
    PRI = "#00d4ff"
    PRI_DIM = "#007a99"
    AMB = "#ffb547"
    ACC = "#ff6b00"
    GREEN = "#00ff88"
    MUTED = "#ff3366"
    TEXT = "#8ffcff"
    TEXT_DIM = "#4a8fa3"
    WHITE = "#d8f8ff"


def _alpha(col_hex: str, a: float) -> QColor:
    c = QColor(col_hex)
    c.setAlphaF(max(0.0, min(1.0, float(a))))
    return c


def _state_color(state: str, muted: bool, speaking: bool) -> tuple[str, QColor]:
    up = str(state or "IDLE").strip().upper()
    if muted or up == "MUTED":
        return "MUTED", QColor(M58.MUTED)
    if speaking or up == "SPEAKING":
        return "SPEAKING", QColor(M58.AMB)
    if up in {"THINKING", "PROCESSING"}:
        return up, QColor("#ffcc00")
    if up in {"ERROR"}:
        return "ERROR", QColor(M58.MUTED)
    if up in {"LISTENING"}:
        return "LISTENING", QColor(M58.GREEN)
    return (up or "IDLE"), QColor(M58.PRI)


def _list_open_windows_win32(limit: int = 8) -> list[tuple[int, str]]:
    """Discover visible top-level desktop windows via Win32 EnumWindows (zero subprocess)."""
    if os.name != "nt" or os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() == "offscreen":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        own_pid = os.getpid()
        results: list[tuple[int, str]] = []
        seen: set[str] = set()
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = " ".join(buf.value.split()).strip()
            if not title or title in {"Program Manager", "Settings"}:
                return True
            short = title.split(" - ")[-1].strip() if " - " in title else title
            key = short.casefold()
            if key not in seen:
                seen.add(key)
                results.append((int(hwnd), short[:14].upper()))
            return len(results) < limit

        user32.EnumWindows(enum_proc(cb), 0)
        return results
    except Exception:
        return []


def _focus_win32_window(hwnd: int) -> None:
    if os.name != "nt":
        return
    with contextlib.suppress(Exception):
        import ctypes

        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)


class Mark58HeaderBar(QWidget):
    """Top Mark-LVIII header: Starburst ArcLogo + JARVIS | Unrestricted/STOP | [STATE] | Live/Project | Clock."""

    projectPillClicked = pyqtSignal()
    unrestrictedToggled = pyqtSignal(bool)
    emergencyStopClicked = pyqtSignal()

    def __init__(self, assistant_name: str = "JARVIS", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = str(assistant_name or "JARVIS").upper()
        self._state = "LISTENING"
        self._muted = False
        self._speaking = False
        self._spin = 0.0
        self._stopped = False
        self._project_pill_text = "AUTO: NO PROJECT"
        self._project_pinned = False
        self._project_pill_rect = QRectF()
        self._unrestricted_enabled = False
        self._computer_status_text = ""
        self._unrestricted_pill_rect = QRectF()
        self._stop_pill_rect = QRectF()
        self._static_bg: QPixmap | None = None
        self._static_bg_key: tuple[Any, ...] | None = None
        self.setFixedHeight(54)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(120)
        self._anim_timer.timeout.connect(self._tick)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._clock_timer.start()
            self._anim_timer.start()

    def _tick_clock(self) -> None:
        if not self.isVisible():
            return
        self.update(QRect(max(0, self.width() - 230), 0, 230, max(1, self.height())))

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._spin = (self._spin + 3.6) % 360.0
        self.update(QRect(8, 2, 42, max(1, self.height() - 4)))

    def set_state(self, state: str, *, muted: bool | None = None, speaking: bool | None = None) -> None:
        self._state = str(state or "LISTENING").upper()
        if muted is not None:
            self._muted = bool(muted)
        if speaking is not None:
            self._speaking = bool(speaking)
        self._static_bg_key = None
        self.update()

    def set_project_context(self, snapshot: dict[str, Any] | None) -> None:
        """Update the Project Brain status pill without performing I/O on the GUI thread."""
        if isinstance(snapshot, dict) and snapshot.get("name"):
            pinned = bool(snapshot.get("pinned"))
            prefix = "PIN" if pinned else "AUTO"
            name = str(snapshot.get("name") or "").strip()
            branch = str(snapshot.get("git_branch") or "").strip()
            dirty = int(snapshot.get("git_dirty_count") or 0)
            text = f"{prefix}: {name}"
            if branch:
                text += f" @ {branch}"
            if dirty > 0:
                text += f" [{dirty}m]"
            self._project_pinned = pinned
            self._project_pill_text = text[:36]
        else:
            self._project_pinned = False
            self._project_pill_text = "AUTO: NO PROJECT"
        self._static_bg_key = None
        self.update()

    def set_unrestricted_enabled(self, enabled: bool) -> None:
        """Update Unrestricted toggle state on the header pill."""
        self._unrestricted_enabled = bool(enabled)
        self._static_bg_key = None
        self.update()

    def set_computer_status(self, status: dict[str, Any] | None) -> None:
        """Update live computer automation badge without doing I/O on the GUI thread."""
        if isinstance(status, dict):
            if "enabled" in status:
                self._unrestricted_enabled = bool(status.get("enabled"))
            backend = str(status.get("active_backend") or status.get("backend") or "").strip().upper()
            step = int(status.get("step_count") or status.get("step") or 0)
            app = str(status.get("active_app") or status.get("app") or "").strip()
            run_id = status.get("active_run_id") or status.get("run_id")
            if backend and (run_id or step > 0):
                short_backend = "CUA" if "CUA" in backend else ("VIS" if "VISION" in backend else backend[:6])
                label = f"{short_backend} · Step {step}"
                if app:
                    label += f" · {app[:14]}"
                self._computer_status_text = label[:34]
            else:
                self._computer_status_text = ""
        else:
            self._computer_status_text = ""
        self._static_bg_key = None
        self.update()

    def mousePressEvent(self, event) -> None:
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if not self._stop_pill_rect.isNull() and self._stop_pill_rect.contains(pos):
                self._unrestricted_enabled = False
                self._computer_status_text = ""
                self._static_bg_key = None
                self.emergencyStopClicked.emit()
                self.update()
                event.accept()
                return
            if not self._unrestricted_pill_rect.isNull() and self._unrestricted_pill_rect.contains(pos):
                self._unrestricted_enabled = not self._unrestricted_enabled
                self._static_bg_key = None
                self.unrestrictedToggled.emit(self._unrestricted_enabled)
                self.update()
                event.accept()
                return
            if not self._project_pill_rect.isNull() and self._project_pill_rect.contains(pos):
                self.projectPillClicked.emit()
                event.accept()
                return
        super().mousePressEvent(event)

    def stop_timers(self) -> None:
        self._stopped = True
        self._clock_timer.stop()
        self._anim_timer.stop()

    def hideEvent(self, event) -> None:
        self._clock_timer.stop()
        self._anim_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._stopped and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            if not self._clock_timer.isActive():
                self._clock_timer.start()
            if not self._anim_timer.isActive():
                self._anim_timer.start()

    def _ensure_static_bg(self, iw: int, ih: int) -> QPixmap:
        key = (
            iw,
            ih,
            self._state,
            self._muted,
            self._speaking,
            self._name,
            self._project_pill_text,
            self._project_pinned,
            self._unrestricted_enabled,
            self._computer_status_text,
        )
        if self._static_bg is not None and self._static_bg_key == key:
            return self._static_bg
        pm = QPixmap(iw, ih)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        if p.isActive():
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                w, h = float(iw), float(ih)
                cx = w * 0.5
                mid_w = min(280.0, w * 0.25)

                # Bottom angled baseline across left, center trapezoid cutout, and right
                poly = QPolygonF([
                    QPointF(0.0, h - 6.0),
                    QPointF(cx - mid_w * 0.56, h - 6.0),
                    QPointF(cx - mid_w * 0.46, 8.0),
                    QPointF(cx + mid_w * 0.46, 8.0),
                    QPointF(cx + mid_w * 0.56, h - 6.0),
                    QPointF(w, h - 6.0),
                ])
                p.setPen(QPen(_alpha(M58.PRI, 0.45), 1.3))
                p.drawPolyline(poly)

                # Fine ruler ticks left and right under subtitle
                p.setPen(QPen(_alpha(M58.PRI, 0.26), 1.0))
                for x in range(62, int(cx - mid_w * 0.58), 6):
                    th = 5.0 if x % 24 == 0 else 2.5
                    p.drawLine(QLineF(x, h - 6.0 - th, x, h - 6.0))
                for x in range(int(cx + mid_w * 0.58), int(w - 16), 6):
                    th = 5.0 if x % 24 == 0 else 2.5
                    p.drawLine(QLineF(x, h - 6.0 - th, x, h - 6.0))

                # Brand & Mark LVIII subtitle
                p.setPen(QColor(M58.WHITE))
                p.setFont(QFont("Segoe UI", 14, QFont.Weight.DemiBold))
                p.drawText(QRectF(56, 4, 240, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._name)
                p.setPen(QColor(M58.TEXT_DIM))
                p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                p.drawText(
                    QRectF(56, 28, 300, 14),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    "MARK LVIII  ·  PERSONAL AI SYSTEM",
                )

                # Center state bracket pill [ ● SPEAKING / MUTED ]
                lbl, st_col = _state_color(self._state, self._muted, self._speaking)
                bw = min(210.0, mid_w * 0.78)
                bx0, bx1 = cx - bw * 0.5, cx + bw * 0.5
                by0, by1 = 12.0, h - 14.0
                p.fillRect(QRectF(bx0, by0, bw, by1 - by0), _alpha(st_col.name(), 0.08))
                p.setPen(QPen(st_col, 1.5))
                for sx, xb in ((1, bx0), (-1, bx1)):
                    p.drawLine(QLineF(xb, by0, xb, by1))
                    p.drawLine(QLineF(xb, by0, xb + sx * 8.0, by0))
                    p.drawLine(QLineF(xb, by1, xb + sx * 8.0, by1))
                dot_g = QRadialGradient(bx0 + 18.0, (by0 + by1) * 0.5, 7.0)
                dot_g.setColorAt(0.0, st_col)
                dot_g.setColorAt(1.0, _alpha(st_col.name(), 0.0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot_g)
                p.drawEllipse(QPointF(bx0 + 18.0, (by0 + by1) * 0.5), 7.0, 7.0)
                p.setBrush(st_col)
                p.drawEllipse(QPointF(bx0 + 18.0, (by0 + by1) * 0.5), 3.0, 3.0)
                p.setPen(st_col)
                p.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
                p.drawText(QRectF(bx0 + 26.0, by0, bw - 32.0, by1 - by0), Qt.AlignmentFlag.AlignCenter, lbl)

                # Unrestricted toggle + STOP button in left-center gap (x=296..bx0-14)
                left_gap_x0 = 296.0
                left_gap_x1 = bx0 - 14.0
                show_stop = self._unrestricted_enabled or bool(self._computer_status_text)
                if left_gap_x1 - left_gap_x0 >= 98.0:
                    unrestr_w = min(114.0, left_gap_x1 - left_gap_x0 - (54.0 if show_stop and left_gap_x1 - left_gap_x0 >= 154.0 else 0.0))
                    unrestr_rect = QRectF(left_gap_x0, by0, unrestr_w, by1 - by0)
                    self._unrestricted_pill_rect = unrestr_rect
                    u_col = QColor(M58.AMB if self._unrestricted_enabled else M58.PRI)
                    p.fillRect(unrestr_rect, _alpha(u_col.name(), 0.14 if self._unrestricted_enabled else 0.04))
                    p.setPen(QPen(_alpha(u_col.name(), 0.85 if self._unrestricted_enabled else 0.38), 1.1))
                    p.drawRect(unrestr_rect)
                    p.setPen(u_col if self._unrestricted_enabled else QColor(M58.TEXT_DIM))
                    p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                    p.drawText(
                        unrestr_rect.adjusted(4.0, 0.0, -4.0, 0.0),
                        Qt.AlignmentFlag.AlignCenter,
                        "UNRESTR: ON" if self._unrestricted_enabled else "UNRESTRICTED",
                    )
                    if show_stop and left_gap_x1 - (unrestr_rect.right() + 6.0) >= 48.0:
                        stop_rect = QRectF(unrestr_rect.right() + 6.0, by0, 48.0, by1 - by0)
                        self._stop_pill_rect = stop_rect
                        s_col = QColor(M58.MUTED)
                        p.fillRect(stop_rect, _alpha(s_col.name(), 0.22))
                        p.setPen(QPen(s_col, 1.3))
                        p.drawRect(stop_rect)
                        p.setPen(s_col)
                        p.drawText(stop_rect, Qt.AlignmentFlag.AlignCenter, "STOP")
                    else:
                        self._stop_pill_rect = QRectF()
                else:
                    self._unrestricted_pill_rect = QRectF()
                    self._stop_pill_rect = QRectF()

                # Project Brain pill (+ optional live computer status badge) in right-center gap before clock
                gap_left = bx1 + 14.0
                gap_right = w - 226.0
                if gap_right - gap_left >= 120.0:
                    pill_w = min(210.0 if self._computer_status_text else 230.0, gap_right - gap_left)
                    pill_x = gap_right - pill_w
                    pill_rect = QRectF(pill_x, by0, pill_w, by1 - by0)
                    self._project_pill_rect = pill_rect
                    pill_col = QColor(M58.GREEN if self._project_pinned else M58.PRI)
                    p.fillRect(pill_rect, _alpha(pill_col.name(), 0.08 if self._project_pinned else 0.04))
                    p.setPen(QPen(_alpha(pill_col.name(), 0.7 if self._project_pinned else 0.35), 1.0))
                    p.drawRect(pill_rect)
                    p.setPen(pill_col if self._project_pinned else QColor(M58.TEXT_DIM))
                    p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                    p.drawText(
                        pill_rect.adjusted(6.0, 0.0, -6.0, 0.0),
                        Qt.AlignmentFlag.AlignCenter,
                        self._project_pill_text,
                    )
                    if self._computer_status_text and (pill_x - 8.0) - gap_left >= 110.0:
                        live_w = min(200.0, (pill_x - 8.0) - gap_left)
                        live_rect = QRectF(pill_x - 8.0 - live_w, by0, live_w, by1 - by0)
                        l_col = QColor(M58.AMB)
                        p.fillRect(live_rect, _alpha(l_col.name(), 0.12))
                        p.setPen(QPen(_alpha(l_col.name(), 0.75), 1.0))
                        p.drawRect(live_rect)
                        p.setPen(l_col)
                        p.drawText(
                            live_rect.adjusted(6.0, 0.0, -6.0, 0.0),
                            Qt.AlignmentFlag.AlignCenter,
                            self._computer_status_text,
                        )
                else:
                    self._project_pill_rect = QRectF()
            finally:
                p.end()
        self._static_bg = pm
        self._static_bg_key = key
        return pm

    def paintEvent(self, event) -> None:
        iw, ih = max(1, self.width()), max(1, self.height())
        static_bg = self._ensure_static_bg(iw, ih)
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            dirty = event.rect() if event is not None and not event.rect().isNull() else QRect(0, 0, iw, ih)
            p.drawPixmap(dirty, static_bg, dirty)

            h = float(ih)
            w = float(iw)
            if dirty.intersects(QRect(8, 2, 42, max(1, ih - 4))):
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                lx, ly, lr = 28.0, h * 0.46, 17.0
                p.setPen(QPen(_alpha(M58.PRI, 0.65), 1.4))
                p.setBrush(QColor(M58.PANEL2))
                p.drawEllipse(QPointF(lx, ly), lr, lr)
                p.save()
                p.translate(lx, ly)
                p.rotate(self._spin)
                p.setPen(QPen(QColor(M58.PRI), 1.3))
                for i in range(12):
                    a = math.radians(i * 30.0)
                    p.drawLine(QLineF(math.cos(a) * 5.0, math.sin(a) * 5.0, math.cos(a) * (lr - 3.0), math.sin(a) * (lr - 3.0)))
                p.restore()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(M58.WHITE))
                p.drawEllipse(QPointF(lx, ly), 3.0, 3.0)

            if dirty.intersects(QRect(max(0, iw - 230), 0, 230, ih)):
                p.setPen(QColor(M58.WHITE))
                p.setFont(QFont("Consolas", 16, QFont.Weight.Normal))
                p.drawText(QRectF(w - 220, 4, 210, 26), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, time.strftime("%H:%M:%S"))
                p.setPen(QColor(M58.TEXT_DIM))
                p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                p.drawText(QRectF(w - 220, 28, 210, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, time.strftime("%a %d %b %Y"))
        finally:
            p.end()


class Mark58Panel(QWidget):
    """Numbered Mark-LVIII glass deck panel with corner brackets, scanlines, ruler ticks & header badge."""

    HEADER = 28

    def __init__(
        self,
        title: str,
        code: str,
        *,
        tag: str = "",
        code_on_right: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = str(title or "")
        self._code = str(code or "")
        self._tag = str(tag or "")
        self._code_on_right = bool(code_on_right)
        self._header_widgets: list[QWidget] = []
        self._panel_bg: QPixmap | None = None
        self._panel_bg_key: tuple[Any, ...] | None = None
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(10, self.HEADER + 6, 10, 10)
        self.body.setSpacing(6)

    def set_tag(self, text: str) -> None:
        self._tag = str(text or "")
        self._panel_bg_key = None
        self.update()

    def add_header_widget(self, w: QWidget) -> None:
        w.setParent(self)
        self._header_widgets.append(w)
        w.show()
        self._place_header_widgets()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_header_widgets()

    def _place_header_widgets(self) -> None:
        x = self.width() - (38 if self._code_on_right else 10)
        for w in reversed(self._header_widgets):
            if w.isHidden():
                continue
            x -= w.width()
            w.move(int(x), int((self.HEADER - w.height()) * 0.5 + 1))
            x -= 6

    def _ensure_panel_bg(self, iw: int, ih: int) -> QPixmap:
        right_used = sum((hw.width() + 6) for hw in self._header_widgets if not hw.isHidden())
        key = (iw, ih, self._title, self._code, self._tag, self._code_on_right, right_used)
        if self._panel_bg is not None and self._panel_bg_key == key:
            return self._panel_bg
        pm = QPixmap(iw, ih)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        if p.isActive():
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                w, h = float(iw), float(ih)
                r = QRectF(1.0, 1.0, w - 2.0, h - 2.0)

                grad = QLinearGradient(0, 0, 0, h)
                grad.setColorAt(0.0, QColor("#021622"))
                grad.setColorAt(0.35, QColor(M58.PANEL))
                grad.setColorAt(1.0, QColor("#00090f"))
                p.fillRect(r, QBrush(grad))

                # Subtle horizontal scanlines
                p.setPen(QPen(_alpha(M58.PRI, 0.04), 1.0))
                for y in range(2, int(h), 3):
                    p.drawLine(QLineF(2, y, w - 2, y))

                # Hairline border + vertical tick marks along opposite edge
                p.setPen(QPen(_alpha(M58.PRI, 0.28), 1.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r)

                tick_x = w - 3.0 if not self._code_on_right else 3.0
                sign = -1.0 if not self._code_on_right else 1.0
                p.setPen(QPen(_alpha(M58.PRI, 0.25), 1.0))
                for y_idx, y in enumerate(range(int(self.HEADER + 8), int(h - 10), 8)):
                    tlen = 5.0 if y_idx % 4 == 0 else 2.5
                    p.drawLine(QLineF(tick_x, y, tick_x + sign * tlen, y))

                # Crisp L-shaped cyan corner brackets
                k = min(14.0, w * 0.12, h * 0.15)
                p.setPen(QPen(QColor(M58.PRI), 1.8))
                for cx, cy, dx, dy in ((1.5, 1.5, 1, 1), (w - 1.5, 1.5, -1, 1), (1.5, h - 1.5, 1, -1), (w - 1.5, h - 1.5, -1, -1)):
                    p.drawLine(QLineF(cx, cy, cx + dx * k, cy))
                    p.drawLine(QLineF(cx, cy, cx, cy + dy * k))

                # Code badge pill ("01" .. "07") + Title + Tag
                code_w = 24.0
                if not self._code_on_right:
                    p.fillRect(QRectF(8, 7, code_w, 15), QColor(M58.PRI))
                    p.setPen(QColor(M58.BG))
                    p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                    p.drawText(QRectF(8, 7, code_w, 15), Qt.AlignmentFlag.AlignCenter, self._code)
                    title_x = 8 + code_w + 8
                    p.setPen(QColor(M58.WHITE))
                    p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
                    p.drawText(QRectF(title_x, 5, w - title_x - 70, 19), Qt.AlignmentFlag.AlignVCenter, self._title)
                    if self._tag:
                        col_tag = M58.AMB if self._tag in {"LIVE", "REC"} else M58.TEXT_DIM
                        p.setPen(QColor(col_tag))
                        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                        right_limit = w - 12 - right_used
                        p.drawText(QRectF(title_x, 6, right_limit - title_x, 17), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._tag)
                else:
                    cx_badge = w - 8 - code_w
                    p.fillRect(QRectF(cx_badge, 7, code_w, 15), QColor(M58.PRI))
                    p.setPen(QColor(M58.BG))
                    p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                    p.drawText(QRectF(cx_badge, 7, code_w, 15), Qt.AlignmentFlag.AlignCenter, self._code)
                    if self._tag:
                        p.setPen(QColor(M58.TEXT_DIM))
                        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                        p.drawText(QRectF(10, 6, 70, 17), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._tag)
                    p.setPen(QColor(M58.WHITE))
                    p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
                    p.drawText(QRectF(72, 5, cx_badge - 80, 19), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._title)

                # Segmented divider rule under header
                yh = float(self.HEADER)
                x = 10.0
                pen_hi = QPen(_alpha(M58.PRI, 0.55), 1.0)
                pen_lo = QPen(_alpha(M58.PRI, 0.20), 1.0)
                split_x = w * 0.45
                while x < w - 12:
                    seg = min(14.0, w - 12 - x)
                    p.setPen(pen_hi if x < split_x else pen_lo)
                    p.drawLine(QLineF(x, yh, x + seg, yh))
                    x += 18.0
            finally:
                p.end()
        self._panel_bg = pm
        self._panel_bg_key = key
        return pm

    def paintEvent(self, event) -> None:
        iw, ih = max(1, self.width()), max(1, self.height())
        bg = self._ensure_panel_bg(iw, ih)
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            dirty = event.rect() if event is not None and not event.rect().isNull() else QRect(0, 0, iw, ih)
            p.drawPixmap(dirty, bg, dirty)
        finally:
            p.end()


class Mark58RingGauge(QWidget):
    """Mark-LVIII 27-segment 270° circular gauge dial with >=85% amber warning highlight."""

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = str(label or "")
        self._value = 0.0
        self._text = "--"
        self.setMinimumSize(78, 82)
        self.setMaximumHeight(96)

    def set_value(self, pct: float, text: str) -> None:
        v = max(0.0, min(100.0, float(pct)))
        txt = str(text)
        if v == self._value and txt == self._text:
            return
        self._value = v
        self._text = txt
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(self.width()), float(self.height())
            r = min(w - 8.0, h - 14.0) * 0.5
            cx, cy = w * 0.5, h * 0.45
            na = self._text in {"--", "N/A"}
            col = _alpha(M58.PRI, 0.45) if na else QColor(M58.AMB if self._value >= 85.0 else M58.PRI)

            n, start_deg, sweep_deg = 27, 225.0, 270.0
            step = sweep_deg / n
            lit = 0 if na else round(n * self._value / 100.0)
            box = QRectF(cx - r * 0.84, cy - r * 0.84, r * 1.68, r * 1.68)

            if lit > 0:
                glow = QPen(_alpha(col.name(), 0.22), max(6.0, r * 0.24))
                glow.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(glow)
                p.drawArc(box, int(start_deg * 16), int(-(lit * step) * 16))

            seg_w = max(3.0, r * 0.14)
            for i in range(n):
                a0 = start_deg - i * step
                pen = QPen(col if i < lit else _alpha(M58.PRI, 0.15), seg_w)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawArc(box, int((a0 - 1.1) * 16), int(-(step - 2.2) * 16))

            # Hairline inner ring
            inner_r = r * 0.58
            p.setPen(QPen(_alpha(M58.PRI, 0.30), 1.0))
            p.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

            p.setPen(QColor(M58.WHITE if not na else M58.TEXT_DIM))
            p.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
            p.drawText(QRectF(cx - 26, cy - 10, 52, 20), Qt.AlignmentFlag.AlignCenter, self._text)

            p.setPen(QColor(M58.TEXT_DIM))
            p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            p.drawText(QRectF(0, h - 18, w, 16), Qt.AlignmentFlag.AlignCenter, self._label)
        finally:
            p.end()


class Mark58OpenWindowsWidget(QWidget):
    """[02] WINDOWS live window tiles with one-click foreground activation."""

    count_changed = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(5)
        self._windows: list[tuple[int, str]] = []
        self._stopped = False

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3500)
        self._poll_timer.timeout.connect(self._poll_if_visible)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._poll_timer.start()
            QTimer.singleShot(300, self._poll_if_visible)

    def _poll_if_visible(self) -> None:
        if self.isVisible():
            self.refresh_windows()

    def stop_timers(self) -> None:
        self._stopped = True
        self._poll_timer.stop()

    def hideEvent(self, event) -> None:
        self._poll_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            not self._stopped
            and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen"
            and not self._poll_timer.isActive()
        ):
            self._poll_timer.start()

    def refresh_windows(self) -> int:
        wins = _list_open_windows_win32(6)
        if wins == self._windows:
            return len(wins)
        self._windows = wins
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        btn_css = (
            f"QPushButton {{ background: {M58.PANEL2}; color: {M58.TEXT}; "
            f"border: 1px solid {M58.BORDER_B}; border-radius: 2px; padding: 5px 6px; "
            f"font-family: 'Consolas', monospace; font-size: 9px; font-weight: bold; }} "
            f"QPushButton:hover {{ border-color: {M58.PRI}; background: #042538; color: {M58.WHITE}; }}"
        )
        for idx, (hwnd, title) in enumerate(wins):
            btn = QPushButton(title)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_css)
            btn.clicked.connect(lambda _c=False, h=hwnd: _focus_win32_window(h))
            self._grid.addWidget(btn, idx // 2, idx % 2)
        self.count_changed.emit(len(wins))
        return len(wins)


class Mark58FileDropBox(QWidget):
    """Exact Mark-LVIII '+ DROP A FILE OR FOLDER · OR CLICK' dashed dropzone."""

    files_dropped = pyqtSignal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)
        self._status = "No file loaded"
        self._hover = False
        self._drag_over = False

    def set_loaded_summary(self, text: str) -> None:
        self._status = str(text or "No file loaded")
        self.update()

    def enterEvent(self, _e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, _e) -> None:
        self._hover = False
        self.update()

    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        mime = e.mimeData()
        if mime is not None and mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            self._drag_over = True
            e.acceptProposedAction()
            self.update()

    def dragLeaveEvent(self, _e) -> None:
        self._drag_over = False
        self.update()

    def dropEvent(self, e: QDropEvent) -> None:
        self._drag_over = False
        mime = e.mimeData()
        if mime is not None and mime.hasUrls():
            paths = [
                Path(u.toLocalFile())
                for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile() and Path(u.toLocalFile()).exists()
            ]
            if paths:
                self._status = paths[0].name if len(paths) == 1 else f"{len(paths)} file pronti"
                self.files_dropped.emit(paths)
                e.acceptProposedAction()
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            chosen, _ = QFileDialog.getOpenFileNames(
                self, "Seleziona file per J.A.R.V.I.S.", str(Path.home()), "Tutti i file (*.*)"
            )
            if chosen:
                paths = [Path(c) for c in chosen]
                self._status = paths[0].name if len(paths) == 1 else f"{len(paths)} file pronti"
                self.files_dropped.emit(paths)
                self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(self.width()), float(self.height())
            r = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
            p.fillRect(r, QColor("#041622" if (self._hover or self._drag_over) else M58.PANEL2))
            pen = QPen(QColor(M58.PRI if (self._hover or self._drag_over) else M58.BORDER_B), 1.2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawRect(r)

            p.setPen(QColor(M58.WHITE if self._hover else M58.TEXT))
            p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            label = (
                "+  DROP A FILE OR FOLDER · OR CLICK"
                if self._status == "No file loaded"
                else f"✓  {self._status}"
            )
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
        finally:
            p.end()


_STARBURST_TRIG_56 = tuple(
    (math.cos(math.radians(i * (360.0 / 56))), math.sin(math.radians(i * (360.0 / 56))))
    for i in range(56)
)


class Mark58DeckCanvas(QWidget):
    """Animated Mark-LVIII Centerpiece: Degree scale, CPU/MEM arcs, Pentagon core, Voice starburst & Oscilloscope."""

    def __init__(self, assistant_name: str = "JARVIS", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = str(assistant_name or "JARVIS").upper()
        self.setMinimumSize(320, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted = False
        self.speaking = False
        self.state = "LISTENING"
        self._amp = 0.0
        self._live_amp = 0.0
        self._phase = 0.0
        self._cpu = 10.0
        self._mem = 72.0
        self._net_text = "28 KB/s"
        self._stopped = False
        self._static_bg: QPixmap | None = None
        self._static_bg_key: tuple[Any, ...] | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(66)
        self._timer.timeout.connect(self._step)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._timer.start()

    def stop_timer(self) -> None:
        self._stopped = True
        self._timer.stop()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            not self._stopped
            and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen"
            and not self._timer.isActive()
        ):
            self._timer.start()

    def set_telemetry(self, cpu: float, mem: float, net_text: str) -> None:
        self._cpu = max(0.0, min(100.0, float(cpu)))
        self._mem = max(0.0, min(100.0, float(mem)))
        self._net_text = str(net_text or "0 B/s")

    def set_audio_level(self, level: float) -> None:
        self._live_amp = max(0.0, min(1.0, float(level)))

    def set_state(self, state: str, *, muted: bool | None = None, speaking: bool | None = None) -> None:
        self.state = str(state or "LISTENING").upper()
        if muted is not None:
            self.muted = bool(muted)
        if speaking is not None:
            self.speaking = bool(speaking)
        self.update()

    def _step(self) -> None:
        if not self.isVisible():
            return
        self._live_amp *= 0.85
        self._amp += (self._live_amp - self._amp) * 0.42
        rate = 0.025 if self.muted else (0.075 if self.speaking else 0.045)
        self._phase = (self._phase + rate) % 1000.0
        self.update()

    def _ensure_static_bg(self, iw: int, ih: int) -> QPixmap:
        cpu_i = int(round(self._cpu))
        mem_i = int(round(self._mem))
        key = (iw, ih, self.muted, self.speaking, self.state, cpu_i, mem_i, self._net_text)
        if self._static_bg is not None and self._static_bg_key == key:
            return self._static_bg
        pm = QPixmap(iw, ih)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        if p.isActive():
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                w, h = float(iw), float(ih)
                cx = w * 0.5
                cy = h * 0.41
                r = min(w * 0.36, h * 0.33)
                if r >= 40:
                    st_lbl, acc_col = _state_color(self.state, self.muted, self.speaking)
                    main_col = QColor(M58.MUTED if self.muted else M58.PRI)

                    def static_arc(rad: float, width: float, start_deg: float, span_deg: float, col: QColor, alpha: float) -> None:
                        pen = QPen(_alpha(col.name(), alpha), width)
                        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                        p.setPen(pen)
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawArc(QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0), int(start_deg * 16), int(span_deg * 16))

                    def arc_text(text: str, rad: float, centre_deg: float, size: int, col: QColor, bottom: bool = False) -> None:
                        p.setFont(QFont("Consolas", size, QFont.Weight.Bold))
                        step = 6.5
                        p.setPen(col)
                        n = len(text)
                        for i, ch in enumerate(text):
                            off = (i - (n - 1) * 0.5) * step
                            ang = centre_deg - off if bottom else centre_deg + off
                            ar = math.radians(ang)
                            p.save()
                            p.translate(cx + math.cos(ar) * rad, cy + math.sin(ar) * rad)
                            p.rotate(ang - 90.0 if bottom else ang + 90.0)
                            p.drawText(QRectF(-8, -8, 16, 16), Qt.AlignmentFlag.AlignCenter, ch)
                            p.restore()

                    # Soft ambient radial glow
                    bg_glow = QRadialGradient(cx, cy, r * 1.15)
                    bg_glow.setColorAt(0.0, _alpha(acc_col.name() if (self.speaking or self.muted) else main_col.name(), 0.22))
                    bg_glow.setColorAt(0.65, _alpha(main_col.name(), 0.05))
                    bg_glow.setColorAt(1.0, _alpha(main_col.name(), 0.0))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(bg_glow)
                    p.drawEllipse(QPointF(cx, cy), r * 1.15, r * 1.15)

                    # 1. Outer 360 degree compass scale (000..330)
                    p.setPen(QPen(_alpha(main_col.name(), 0.38), 1.0))
                    for i in range(180):
                        deg = i * 2
                        a = math.radians(deg - 90)
                        r0 = r * (0.955 if deg % 10 == 0 else 0.98)
                        p.drawLine(QLineF(cx + math.cos(a) * r0, cy + math.sin(a) * r0, cx + math.cos(a) * r, cy + math.sin(a) * r))
                    if r > 105:
                        p.setFont(QFont("Consolas", 7))
                        p.setPen(_alpha(main_col.name(), 0.62))
                        for deg in range(0, 360, 30):
                            a = math.radians(deg - 90)
                            tx, ty = cx + math.cos(a) * r * 1.07, cy + math.sin(a) * r * 1.07
                            p.drawText(QRectF(tx - 14, ty - 7, 28, 14), Qt.AlignmentFlag.AlignCenter, f"{deg:03d}")

                    # 3. CPU (left) and MEM (right) arcs + Curved JARVIS & MARK LVIII labels
                    static_arc(r * 0.78, 3.0, 128.0, 104.0, main_col, 0.16)
                    static_arc(r * 0.78, 3.8, 128.0, 104.0 * (self._cpu / 100.0), main_col, 0.90)
                    static_arc(r * 0.78, 3.0, 52.0, -104.0, main_col, 0.16)
                    static_arc(r * 0.78, 3.8, 52.0, -104.0 * (self._mem / 100.0), QColor(M58.AMB if self._mem >= 85 else main_col.name()), 0.90)

                    arc_text("  ".join(self._name), r * 0.80, 270.0, 9, QColor(M58.WHITE), bottom=False)
                    arc_text("MARK LVIII", r * 0.80, 90.0, 8, _alpha(main_col.name(), 0.72), bottom=True)

                    # CPU / MEM / NET live text readouts
                    p.setFont(QFont("Consolas", 8))
                    p.setPen(_alpha(main_col.name(), 0.68))
                    p.drawText(QRectF(cx - r * 0.72, cy - 22, 48, 14), Qt.AlignmentFlag.AlignCenter, "CPU")
                    p.drawText(QRectF(cx + r * 0.72 - 48, cy - 22, 48, 14), Qt.AlignmentFlag.AlignCenter, "MEM")
                    p.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
                    p.setPen(QColor(M58.WHITE))
                    p.drawText(QRectF(cx - r * 0.72, cy - 6, 48, 18), Qt.AlignmentFlag.AlignCenter, f"{self._cpu:.0f}%")
                    p.drawText(QRectF(cx + r * 0.72 - 48, cy - 6, 48, 18), Qt.AlignmentFlag.AlignCenter, f"{self._mem:.0f}%")
                    p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                    p.setPen(_alpha(main_col.name(), 0.75))
                    p.drawText(QRectF(cx - 80, cy + r * 0.56, 160, 16), Qt.AlignmentFlag.AlignCenter, f"NET  {self._net_text}")

                    # Bottom State Brackets [ SPEAKING ]
                    sy = cy + r * 1.20
                    p.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
                    p.setPen(acc_col)
                    p.drawText(QRectF(0, sy, w, 20), Qt.AlignmentFlag.AlignCenter, st_lbl)
                    bx = 76.0
                    p.setPen(QPen(_alpha(acc_col.name(), 0.85), 1.4))
                    for sg in (-1.0, 1.0):
                        x0 = cx + sg * bx
                        p.drawLine(QLineF(x0, sy + 1, x0, sy + 19))
                        p.drawLine(QLineF(x0, sy + 1, x0 - sg * 6, sy + 1))
                        p.drawLine(QLineF(x0, sy + 19, x0 - sg * 6, sy + 19))
                        lg = QLinearGradient(x0 + sg * 8, 0, x0 + sg * 110, 0)
                        lg.setColorAt(0.0, _alpha(acc_col.name(), 0.55))
                        lg.setColorAt(1.0, _alpha(acc_col.name(), 0.0))
                        p.setPen(QPen(QBrush(lg), 1.0))
                        p.drawLine(QLineF(x0 + sg * 8, sy + 10, x0 + sg * 110, sy + 10))
                        p.setPen(QPen(_alpha(acc_col.name(), 0.85), 1.4))
            finally:
                p.end()
        self._static_bg = pm
        self._static_bg_key = key
        return pm

    def paintEvent(self, _event) -> None:
        iw, ih = max(1, self.width()), max(1, self.height())
        static_bg = self._ensure_static_bg(iw, ih)
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.drawPixmap(0, 0, static_bg)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(iw), float(ih)
            cx = w * 0.5
            cy = h * 0.41
            r = min(w * 0.36, h * 0.33)
            if r < 40:
                return

            t = self._phase
            amp = self._amp
            _st_lbl, acc_col = _state_color(self.state, self.muted, self.speaking)
            main_col = QColor(M58.MUTED if self.muted else M58.PRI)

            def arc(rad: float, start_deg: float, span_deg: float, pen: QPen) -> None:
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawArc(QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0), int(start_deg * 16), int(span_deg * 16))

            pen_reticle = QPen(_alpha(main_col.name(), 0.85), 2.2)
            pen_reticle.setCapStyle(Qt.PenCapStyle.FlatCap)
            for k in range(4):
                arc(r * 1.03, 45.0 + k * 90.0 + t * 2.5 - 9.0, 18.0, pen_reticle)

            # 2. 36-segment running arc ring
            pen_hi = QPen(_alpha(main_col.name(), 0.88), 4.2)
            pen_hi.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen_lo = QPen(_alpha(main_col.name(), 0.25), 2.2)
            pen_lo.setCapStyle(Qt.PenCapStyle.FlatCap)
            head = (t * 28.0) % 360.0
            for i in range(36):
                st = i * 10.0 - t * 6.0
                d = ((head - st) % 360.0)
                hi = d < 36.0
                arc(r * 0.90, st + 1.5, 7.0, pen_hi if hi else pen_lo)

            # 4. Radar sweep beam & elliptical orbital rings
            sweep_r = r * 0.68
            p.save()
            p.translate(cx, cy)
            p.rotate(-t * 36.0)
            p.setPen(Qt.PenStyle.NoPen)
            sweep_hex = acc_col.name() if self.muted else main_col.name()
            for s_idx in range(6):
                p.setBrush(_alpha(sweep_hex, 0.08 * (1.0 - s_idx / 6.0)))
                p.drawPie(QRectF(-sweep_r, -sweep_r, sweep_r * 2.0, sweep_r * 2.0), int((s_idx * 7) * 16), 7 * 16)
            p.restore()

            orb_pen = QPen(_alpha(main_col.name(), 0.34), 1.1)
            orb_dot = _alpha(acc_col.name(), 0.85)
            for tilt, spin_dir, rx_f, ry_f in ((28.0, 1.0, 0.62, 0.28), (-28.0, -1.0, 0.62, 0.28)):
                p.save()
                p.translate(cx, cy)
                p.rotate(tilt)
                p.setPen(orb_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(0, 0), r * rx_f, r * ry_f)
                ang = t * 1.4 * spin_dir
                px, py = math.cos(ang) * r * rx_f, math.sin(ang) * r * ry_f
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(orb_dot)
                p.drawEllipse(QPointF(px, py), 3.0, 3.0)
                p.restore()

            # 5. Broken concentric gyro rings
            pen_gyro_main = QPen(_alpha(main_col.name(), 0.72), 1.8)
            pen_gyro_main.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen_gyro_acc = QPen(_alpha(acc_col.name(), 0.72), 1.8)
            pen_gyro_acc.setCapStyle(Qt.PenCapStyle.FlatCap)
            for rr, seg_count, span_deg, spd, g_pen in (
                (0.55, 4, 52.0, 18.0, pen_gyro_main),
                (0.47, 3, 74.0, -24.0, pen_gyro_main),
                (0.39, 5, 36.0, 30.0, pen_gyro_acc),
            ):
                base = (t * spd) % 360.0
                for s_i in range(seg_count):
                    arc(r * rr, base + s_i * (360.0 / seg_count), span_deg, g_pen)

            # 6. Rotating Pentagon Wireframe
            p_rad = r * 0.44
            poly = QPolygonF()
            for v in range(5):
                va = math.radians(v * 72.0 + t * 12.0)
                poly.append(QPointF(cx + math.cos(va) * p_rad, cy + math.sin(va) * p_rad))
            p.setPen(QPen(_alpha(acc_col.name() if self.speaking else main_col.name(), 0.65), 1.3))
            p.setBrush(_alpha(main_col.name(), 0.05))
            p.drawPolygon(poly)

            # 7. Voice Starburst Bars + Glowing Center Core
            ring_in = r * 0.14
            p.setPen(QPen(_alpha(acc_col.name(), 0.85 if self.speaking else 0.45), 1.8))
            t28 = t * 2.8
            for i, (ca, sa) in enumerate(_STARBURST_TRIG_56):
                wob = 0.5 + 0.5 * math.sin(t28 + i * 0.45)
                bar_len = (0.04 + 0.18 * amp * wob) * r if not self.muted else 0.025 * r
                if self.speaking and bar_len < 0.08 * r:
                    bar_len = 0.08 * r + 0.06 * r * wob
                p.drawLine(
                    QLineF(
                        cx + ca * ring_in,
                        cy + sa * ring_in,
                        cx + ca * (ring_in + bar_len),
                        cy + sa * (ring_in + bar_len),
                    )
                )

            core_r = r * (0.14 + 0.05 * amp)
            core_g = QRadialGradient(cx, cy, core_r * 1.4)
            core_g.setColorAt(0.0, QColor(M58.WHITE))
            core_g.setColorAt(0.35, acc_col)
            core_g.setColorAt(1.0, _alpha(acc_col.name(), 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(core_g)
            p.drawEllipse(QPointF(cx, cy), core_r * 1.4, core_r * 1.4)

            # 8. Live Oscilloscope Waveform
            sy = cy + r * 1.20
            wy = sy + 38.0
            span = min(w * 0.65, 360.0)
            path = QPainterPath()
            n_pts = 72
            for i in range(n_pts + 1):
                u = i / n_pts
                env = math.sin(u * math.pi) ** 1.4
                x = cx - span * 0.5 + u * span
                if self.muted:
                    yv = 0.0
                else:
                    wv = math.sin(u * 20.0 + t * 1.9) * 0.55 + math.sin(u * 38.0 - t * 2.8) * 0.30
                    amp_eff = max(0.28, amp) if self.speaking else max(0.06, amp)
                    yv = env * (2.0 + amp_eff * 18.0) * wv
                (path.moveTo if i == 0 else path.lineTo)(QPointF(x, wy - yv))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_alpha(acc_col.name(), 0.18), 4.5))
            p.drawPath(path)
            p.setPen(QPen(acc_col, 1.5))
            p.drawPath(path)
        finally:
            p.end()


class _Mark58DockBtn(QPushButton):
    """Circular vector-drawn tactical dock button (SETUP, CONTROLS, BOARD, IDE, LOOK, PLUGINS, MEMORY, SCREEN)."""

    def __init__(self, key: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._label = label
        self.setCheckable(True)
        self.setFixedSize(62, 56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(self.width()), float(self.height())
            cx, cy = w * 0.5, 22.0
            r = 16.0
            on = self.isChecked()
            hov = self.underMouse()
            col = QColor(M58.AMB if on else (M58.WHITE if hov else M58.PRI))

            p.setPen(QPen(_alpha(col.name(), 0.95 if (on or hov) else 0.55), 1.4))
            p.setBrush(QColor("#062638" if on else ("#031926" if hov else M58.PANEL2)))
            p.drawEllipse(QPointF(cx, cy), r, r)

            # Minimal geometric icon per key
            p.setPen(QPen(col, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            if self._key == "setup":
                p.drawEllipse(QPointF(cx, cy), 5.0, 5.0)
                for a in range(0, 360, 45):
                    rad = math.radians(a)
                    p.drawLine(QLineF(cx + math.cos(rad) * 6.5, cy + math.sin(rad) * 6.5, cx + math.cos(rad) * 9.0, cy + math.sin(rad) * 9.0))
            elif self._key == "controls":
                for dy, ox in ((-5.0, -3.0), (0.0, 3.0), (5.0, -2.0)):
                    p.drawLine(QLineF(cx - 7, cy + dy, cx + 7, cy + dy))
                    p.drawEllipse(QPointF(cx + ox, cy + dy), 1.8, 1.8)
            elif self._key == "look":
                p.drawEllipse(QPointF(cx, cy), 7.0, 7.0)
                p.setBrush(col)
                p.drawPie(QRectF(cx - 7, cy - 7, 14, 14), 90 * 16, 180 * 16)
            elif self._key == "plugins":
                p.drawLine(QLineF(cx - 3, cy - 7, cx - 3, cy - 2))
                p.drawLine(QLineF(cx + 3, cy - 7, cx + 3, cy - 2))
                p.drawRect(QRectF(cx - 5, cy - 2, 10, 6))
                p.drawLine(QLineF(cx, cy + 4, cx, cy + 8))
            elif self._key == "memory":
                p.drawRect(QRectF(cx - 5, cy - 5, 10, 10))
                for d in (-3, 0, 3):
                    p.drawLine(QLineF(cx + d, cy - 8, cx + d, cy - 5))
                    p.drawLine(QLineF(cx + d, cy + 5, cx + d, cy + 8))
                    p.drawLine(QLineF(cx - 8, cy + d, cx - 5, cy + d))
                    p.drawLine(QLineF(cx + 5, cy + d, cx + 8, cy + d))
            elif self._key == "board":
                p.drawEllipse(QPointF(cx, cy - 4), 2.5, 2.5)
                p.drawEllipse(QPointF(cx - 5, cy + 4), 2.5, 2.5)
                p.drawEllipse(QPointF(cx + 5, cy + 4), 2.5, 2.5)
                p.drawLine(QLineF(cx, cy - 1, cx - 4, cy + 2))
                p.drawLine(QLineF(cx, cy - 1, cx + 4, cy + 2))
            elif self._key == "ide":
                p.drawLine(QLineF(cx - 2, cy - 4, cx - 7, cy))
                p.drawLine(QLineF(cx - 7, cy, cx - 2, cy + 4))
                p.drawLine(QLineF(cx + 2, cy - 4, cx + 7, cy))
                p.drawLine(QLineF(cx + 7, cy, cx + 2, cy + 4))
            elif self._key == "gev":
                p.drawEllipse(QPointF(cx, cy), 7.5, 7.5)
                p.drawEllipse(QPointF(cx, cy), 3.2, 7.5)
                p.drawLine(QLineF(cx - 7.5, cy, cx + 7.5, cy))
                p.drawEllipse(QPointF(cx, cy), 1.5, 1.5)
            else:  # screen
                for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                    px, py = cx - sx * 7, cy - sy * 6
                    p.drawLine(QLineF(px, py, px + sx * 4, py))
                    p.drawLine(QLineF(px, py, px, py + sy * 4))

            p.setPen(col if (on or hov) else QColor(M58.TEXT_DIM))
            p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
            p.drawText(QRectF(0, h - 15, w, 14), Qt.AlignmentFlag.AlignCenter, self._label)
        finally:
            p.end()


class Mark58DockBar(QWidget):
    """Bottom chamfered Mark-LVIII trapezoid dock + live engine/mic telemetry & shortcuts."""

    def __init__(self, on_action: Callable[[str], None] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_action = on_action
        self._muted = False
        self._speaking = False
        self.setFixedHeight(64)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)
        lay.addStretch(1)

        self.buttons: dict[str, _Mark58DockBtn] = {}
        items = (
            ("setup", "SETUP", "audio"),
            ("controls", "CONTROLS", "toggle_controls"),
            ("look", "LOOK", "customize"),
            ("plugins", "PLUGINS", "plugins"),
            ("memory", "MEMORY", "memory"),
            ("board", "BOARD", "page_whiteboard"),
            ("ide", "IDE", "page_lab"),
            ("gev", "GEV", "gev"),
            ("screen", "SCREEN", "fullscreen"),
        )
        for key, lbl, act in items:
            btn = _Mark58DockBtn(key, lbl, self)
            btn.clicked.connect(lambda _c=False, a=act: self._emit(a))
            lay.addWidget(btn)
            self.buttons[key] = btn

        lay.addStretch(1)

    def _emit(self, action: str) -> None:
        if callable(self._on_action):
            self._on_action(action)

    def set_status(self, *, muted: bool, speaking: bool) -> None:
        self._muted = bool(muted)
        self._speaking = bool(speaking)
        self.update()

    def set_active_key(self, active: str) -> None:
        for k, btn in self.buttons.items():
            btn.setChecked(k == active)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = float(self.width()), float(self.height())
            cx = w * 0.5
            dock_w = min(630.0, w * 0.64)
            cut = 16.0

            # Chamfered dock trapezoid background
            trap = QPolygonF([
                QPointF(cx - dock_w * 0.5 + cut, 4.0),
                QPointF(cx + dock_w * 0.5 - cut, 4.0),
                QPointF(cx + dock_w * 0.5, h - 2.0),
                QPointF(cx - dock_w * 0.5, h - 2.0),
            ])
            p.setPen(QPen(_alpha(M58.PRI, 0.55), 1.3))
            p.setBrush(QColor(M58.PANEL))
            p.drawPolygon(trap)

            # Side rail lines
            p.setPen(QPen(_alpha(M58.PRI, 0.25), 1.0))
            p.drawLine(QLineF(0, 12, cx - dock_w * 0.5 + cut * 0.5, 12))
            p.drawLine(QLineF(cx + dock_w * 0.5 - cut * 0.5, 12, w, 12))

            # Left status indicators: ● ENGINE · GEMINI LIVE   ● MIC · LIVE / MUTED
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(M58.GREEN))
            p.drawEllipse(QPointF(16, h * 0.58), 3.0, 3.0)
            p.setBrush(QColor(M58.MUTED if self._muted else M58.GREEN))
            p.drawEllipse(QPointF(158, h * 0.58), 3.0, 3.0)

            p.setPen(QColor(M58.TEXT_DIM))
            p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            p.drawText(QRectF(24, h * 0.58 - 8, 128, 16), Qt.AlignmentFlag.AlignVCenter, "ENGINE · GEMINI LIVE")
            p.setPen(QColor(M58.MUTED if self._muted else M58.TEXT_DIM))
            p.drawText(
                QRectF(166, h * 0.58 - 8, 110, 16),
                Qt.AlignmentFlag.AlignVCenter,
                "MIC · MUTED" if self._muted else "MIC · LIVE",
            )

            # Right shortcut strip
            p.setPen(QColor(M58.TEXT_DIM))
            p.drawText(
                QRectF(w - 230, h * 0.58 - 8, 218, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "F11 FULLSCREEN  ·  ESC INTERRUPT",
            )
        finally:
            p.end()
