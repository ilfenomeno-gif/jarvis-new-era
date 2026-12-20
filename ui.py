from __future__ import annotations

import asyncio
import atexit
import html
import json
import logging
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PyQt6.QtTest import QTest

    from gemini_chat_window import GeminiChatPanel, GeminiChatWindow
    from gev_chat import GevJarvisChat

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

from PyQt6.QtCore import (
    QEasingCurve,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.animations import ScanlineOverlay, start_pulsing_glow
from core.browser_automation import BrowserAutomation
from core.browser_interaction import normalize_link_text, normalize_web_key
from core.browser_url import normalize_http_url
from core.gev_chrome import open_chrome_url
from core.hud_animator import STATE_NAMES, HudAnimator
from core.oauth_flow import GOOGLE_CLIENT_ID_ERROR, is_google_client_id_valid
from core.page_reader import PageSpeechWorker
from core.ui_panels import (
    DOCKS,
    LAYOUT_VERSION,
    PanelState,
    layout_anomalies,
    layout_path,
    load_layout,
    resolve,
    save_layout,
    wants_chat,
)
from ui_components.hud_host import (
    _IRIS_AUTO_ENTRY_SCRIPT,
    ViewerBridge,
    _configure_iris_page,
    _GEVWebEnginePage,
    _HudBrowserPage,
    _SafeBrowserPage,
    _ViewerPage,
)

_GEV_URL = "http://127.0.0.1:4173/?ui=panels"


def _gev_url() -> str:
    """GEV page URL; the plugin publishes the port it actually bound (4173 unless it was busy)."""
    port = os.environ.get("JARVIS_GEV_PORT", "")
    if port.isdigit() and 1024 <= int(port) <= 65535:
        return f"http://127.0.0.1:{port}/?ui=panels"
    return _GEV_URL


def _gev_port_ready() -> bool:
    """Return True when the local GEV Vite server is accepting connections."""
    import socket
    from urllib.parse import urlparse

    port_env = os.environ.get("JARVIS_GEV_PORT", "")
    try:
        from plugins import gev_plugin

        health_fn = getattr(gev_plugin, "_gev_server_is_healthy", None)
        if callable(health_fn):
            if health_fn():
                return True
            if not (port_env.isdigit() and int(port_env) != getattr(gev_plugin, "GEV_PORT", 4173)):
                return False
    except Exception:
        pass
    parsed = urlparse(_gev_url())
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 4173
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False

_GEV_LAYERS = {
    "flights": "flights",
    "vessels": "ais-live-vessels",
    "satellites": "satellites",
    "earthquakes": "earthquakes",
    "fires": "fire-perimeters",
    "cctv": "cctv",
}
_GEV_FOLLOW_KINDS = {
    "flight": "aircraft",
    "satellite": "satellite",
}
_GEV_MAX_SAFE_JS_INTEGER = 2**53 - 1
_JARVIS_VISUAL_STATES = STATE_NAMES


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


_DEFAULT_W, _DEFAULT_H = 980, 700
_MIN_W,     _MIN_H     = 820, 580
_LEFT_W  = 148
_RIGHT_W = 340

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


from core.hw_metrics import HardwareMetricsService as _SysMetrics
from ui_components.theme import (
    _HUE_LINKED,
    _PALETTE_DEFAULTS,
    DEFAULT_UI_COLOR,
    C,
    apply_ui_accent,
    current_palette,
    qcol,
    retheme_all_widgets,
)

_metrics: _SysMetrics | None = None
_metrics_lock = threading.Lock()
_metrics_atexit_registered = False


def _get_metrics() -> _SysMetrics:
    global _metrics, _metrics_atexit_registered
    if _metrics is not None:
        return _metrics
    with _metrics_lock:
        if _metrics is None:
            instance = _SysMetrics()
            _metrics = instance
            if not _metrics_atexit_registered:
                atexit.register(instance.close)
                _metrics_atexit_registered = True
        return _metrics

class HudCanvas(QWidget):
    animationChanged = pyqtSignal(object)

    def __init__(self, face_path: str, assistant_name: str = "J.A.R.V.I.S", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self.motion_state = "idle"
        self._hud_animator = HudAnimator()
        self._animation_values = self._hud_animator.update(_allow_reload=False)
        self.reduced_motion = os.environ.get("JARVIS_REDUCED_MOTION") == "1"
        self._error_started: float | None = None
        self._error_flash = 0.0
        self._assistant_name = assistant_name

        # Optional holographic avatar (ported from Mark-LVI), strictly opt-in:
        # drawn only when hud_style == "face" AND core.avatar imports cleanly.
        # Default hud_style is "core" (see memory.config_manager), so an
        # untouched install renders exactly as before.
        self._holo_avatar = None
        try:
            from memory.config_manager import get_hud_style
            self._hud_style = get_hud_style()
        except Exception:
            self._hud_style = "core"
        if self._hud_style == "face":
            try:
                from core.avatar import HoloAvatar
                self._holo_avatar = HoloAvatar()
            except Exception:
                self._holo_avatar = None

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.monotonic()
        self._scan       = 0.0
        self._scan2      = 180.0
        self._rings      = [0.0, 120.0, 240.0]
        self._pulses: list[float] = [0.0, 50.0, 100.0]
        self._blink      = True
        self._blink_tick = 0
        self._particles: list[list[float]] = []
        self._face_px: QPixmap | None = None
        self._static_px: QPixmap | None = None
        self._static_key: tuple | None = None
        self._load_face(face_path)
        self._last_step_t = time.monotonic()

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        self._base_scale = 1.0    # slow "breathing" target; amp is added per-frame
        self._base_halo  = 55.0
        self._cpu_percent = 0.0
        self._gpu_percent = -1.0
        self._projection_status = "WAITING FOR 3D MODEL"

        self._frame = 0
        try:
            fps = float(os.environ.get("JARVIS_UI_FPS", "30"))
        except ValueError:
            fps = 30.0
        self._paint_every = 1 if self.reduced_motion else max(1, round(60 / max(1.0, fps)))
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(33 if self.reduced_motion else 17)

    def set_jarvis_state(self, state: str) -> None:
        normalized = state.strip().lower()
        if normalized not in _JARVIS_VISUAL_STATES:
            raise ValueError(f"Unsupported JARVIS visual state: {state}")
        target = self._hud_animator.set_state(normalized)
        if normalized == "error" or normalized != self.motion_state:
            self._error_started = (
                time.monotonic() if normalized == "error" else None
            )
            self._error_flash = 0.0
        self.motion_state = normalized
        self.animationChanged.emit(target)

    def animation_snapshot(self) -> dict:
        return self._hud_animator.target_snapshot()

    def poll_hud_reload(self) -> bool:
        try:
            reloaded = self._hud_animator.poll_reload()
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).error("HUD configuration reload failed: %s", exc)
            return False
        if reloaded:
            self._animation_values = self._hud_animator.update(_allow_reload=False)
            self.animationChanged.emit(self.animation_snapshot())
            self.update()
        return reloaded

    def stop_animations(self) -> None:
        self._tmr.stop()

    def closeEvent(self, event) -> None:
        self.stop_animations()
        super().closeEvent(event)

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def set_system_metrics(self, cpu: float, gpu: float) -> None:
        self._cpu_percent = max(0.0, min(100.0, float(cpu)))
        self._gpu_percent = float(gpu)
        self.update()

    def set_projection_status(self, status: str) -> None:
        self._projection_status = str(status or "WAITING FOR 3D MODEL")[:36].upper()
        self.update()

    def glance(self, dx: float = 0.0, dy: float = 0.0, hold: float = 1.1) -> None:
        avatar = getattr(self, "_holo_avatar", None)
        if avatar is not None:
            avatar.glance(dx, dy, hold)

    def _load_face(self, path: str):
        try:
            import io

            from PIL import Image, ImageDraw
            img = Image.open(path).convert("RGBA")
            sz  = min(img.size)
            img = img.resize((sz, sz), Image.LANCZOS)
            mk  = Image.new("L", (sz, sz), 0)
            ImageDraw.Draw(mk).ellipse((2, 2, sz - 2, sz - 2), fill=255)
            img.putalpha(mk)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap(); px.loadFromData(buf.getvalue())
            self._face_px = px
        except Exception:
            self._face_px = None

    def _step(self):
        if not self.reduced_motion:
            self._tick += 1
        now = time.monotonic()
        self._animation_values = self._hud_animator.update(now, _allow_reload=False)
        ring_speed = self._animation_values["ring_speed"]
        glow_intensity = self._animation_values["glow_intensity"]

        # ── Live audio reactivity ────────────────────────────────────────────
        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth it.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp
        
        dt = now - getattr(self, '_last_step_t', now)
        self._last_step_t = now

        # Optional holographic avatar: advance its animation off the same
        # smoothed audio level the core uses, so the mouth never drifts.
        if self._holo_avatar is not None:
            try:
                self._holo_avatar.step(dt, amp, speaking=self.speaking,
                                       muted=self.muted, state=self.state)
            except Exception:
                pass

        # Slow "breathing" base target (random shimmer), refreshed on a timer.
        if not self.reduced_motion and now - self._last_t > (
            0.12 if self.speaking else 0.5
        ):
            if self.speaking:
                self._base_scale = 1.03
                self._base_halo  = 122.0
            elif self.muted:
                self._base_scale = random.uniform(0.998, 1.002)
                self._base_halo  = random.uniform(15, 28)
            else:
                self._base_scale = random.uniform(1.001, 1.008)
                self._base_halo  = random.uniform(48, 68)
            self._last_t = now

        # Every frame, the live audio level lifts the target on top of the base
        # — this is what makes the core visibly pulse to the actual voice.
        if self.muted:
            self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
        elif self.speaking:
            self._tgt_scale = self._base_scale + amp * 0.13
            self._tgt_halo  = (self._base_halo + amp * 95.0) * glow_intensity
        else:
            self._tgt_scale = self._base_scale + amp * 0.06
            self._tgt_halo  = (self._base_halo + amp * 75.0) * glow_intensity
        if self.motion_state == "error":
            elapsed = now - (self._error_started or now)
            self._error_flash = (
                0.5 + 0.5 * math.sin(elapsed * math.tau * 2.5)
                if elapsed < 0.8 and not self.reduced_motion
                else 0.0
            )
            self._tgt_halo = (
                self._base_halo + 45.0 * self._error_flash
            ) * glow_intensity

        sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
        self._scale += (self._tgt_scale - self._scale) * sp
        self._halo  += (self._tgt_halo  - self._halo)  * sp

        if not self.reduced_motion:
            boost = 1.0 + amp * 1.6
            if self.motion_state == "thinking":
                speeds = [1.5, -1.1, 2.1]
            elif self.speaking:
                speeds = [1.3, -0.9, 2.0]
            else:
                speeds = [0.55, -0.35, 0.9]
            for i, speed in enumerate(speeds):
                self._rings[i] = (self._rings[i] + speed * ring_speed * boost) % 360

            self._scan = (
                self._scan + (3.0 if self.speaking else 1.3) * ring_speed * boost
            ) % 360
            self._scan2 = (
                self._scan2 + (-2.0 if self.speaking else -0.75) * ring_speed * boost
            ) % 360

            fw = min(self.width(), self.height())
            lim = fw * 0.74
            pulse_speed = (4.2 if self.speaking else 2.0) * ring_speed
            self._pulses = [
                radius + pulse_speed
                for radius in self._pulses
                if radius + pulse_speed < lim
            ]
            if len(self._pulses) < 3 and random.random() < (
                0.07 if self.speaking else 0.025
            ):
                self._pulses.append(0.0)

            max_particles = int(self._animation_values["particle_count"])
            spawn_chance = min(0.9, max_particles / 24)
            spawn_count = max(1, math.ceil(max_particles / 24))
            if max_particles and random.random() < spawn_chance:
                cx, cy = self.width() / 2, self.height() / 2
                for _ in range(spawn_count):
                    if len(self._particles) >= max_particles:
                        break
                    angle = random.uniform(0, 2 * math.pi)
                    start_radius = fw * 0.28
                    self._particles.append([
                        cx + math.cos(angle) * start_radius,
                        cy + math.sin(angle) * start_radius,
                        math.cos(angle) * random.uniform(0.9, 2.4),
                        math.sin(angle) * random.uniform(0.9, 2.4) - 0.4,
                        1.0,
                    ])
            self._particles = [
                [
                    particle[0] + particle[2],
                    particle[1] + particle[3],
                    particle[2] * 0.97,
                    particle[3] * 0.97,
                    particle[4] - 0.028,
                ]
                for particle in self._particles
                if particle[4] > 0
            ]
            self._particles = self._particles[:max_particles]

            self._blink_tick += 1
            if self._blink_tick >= 38:
                self._blink = not self._blink
                self._blink_tick = 0
        else:
            self._pulses.clear()
            self._particles.clear()
        # Logic stays at 60 Hz so motion speed is unchanged; only repaints are capped (default 30 fps).
        self._frame += 1
        if self._frame % self._paint_every == 0:
            self.update()

    def _rebuild_static_cache(self, W: int, H: int, fw: int, state_color: str, dpr: float) -> None:
        cx, cy = W / 2, H / 2
        px = QPixmap(max(1, int(W * dpr)), max(1, int(H * dpr)))
        px.setDevicePixelRatio(dpr)
        c = QPainter(px)
        c.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = QLinearGradient(0, 0, W, H)
        background.setColorAt(0.0, qcol(C.BG))
        background.setColorAt(0.52, qcol(C.DARK))
        background.setColorAt(1.0, qcol(C.BG))
        c.fillRect(QRectF(0, 0, W, H), QBrush(background))

        c.setPen(QPen(qcol(C.PRI_GHO), 1))
        for x in range(0, W, 48):
            for y in range(0, H, 48):
                c.drawPoint(x, y)

        t_out, t_in = fw * 0.497, fw * 0.474
        c.setPen(QPen(qcol(state_color, 140), 1))
        for deg in range(0, 360, 10):
            rad = math.radians(deg)
            inn = t_in if deg % 30 == 0 else t_in + 6
            c.drawLine(
                QPointF(cx + t_out * math.cos(rad), cy - t_out * math.sin(rad)),
                QPointF(cx + inn  * math.cos(rad), cy - inn  * math.sin(rad)),
            )

        ch_r, gap_h = fw * 0.51, fw * 0.16
        c.setPen(QPen(qcol(state_color, 40), 1))
        c.drawLine(QPointF(cx - ch_r, cy), QPointF(cx - gap_h, cy))
        c.drawLine(QPointF(cx + gap_h, cy), QPointF(cx + ch_r, cy))
        c.drawLine(QPointF(cx, cy - ch_r), QPointF(cx, cy - gap_h))
        c.drawLine(QPointF(cx, cy + gap_h), QPointF(cx, cy + ch_r))

        bl = 24
        hl, hr = cx - fw // 2, cx + fw // 2
        ht, hb = cy - fw // 2, cy + fw // 2
        c.setPen(QPen(qcol(state_color, 210), 2))
        for bx, by, dx, dy in [(hl,ht,1,1),(hr,ht,-1,1),(hl,hb,1,-1),(hr,hb,-1,-1)]:
            c.drawLine(QPointF(bx, by), QPointF(bx + dx * bl, by))
            c.drawLine(QPointF(bx, by), QPointF(bx, by + dy * bl))
        c.end()
        self._static_px = px
        self._static_key = (W, H, state_color, dpr, C.BG, C.DARK, C.PRI_GHO)

    def hideEvent(self, e):
        self._tmr.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        if not self._tmr.isActive():
            self._last_step_t = time.monotonic()
            self._tmr.start(33 if self.reduced_motion else 17)
        super().showEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():      # device not ready (e.g. 0-size during layout) — skip cleanly
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)
        state_color = self._animation_values["core_color"]
        static_state_color = self._animation_values["target_core_color"]
        accent_color = C.MUTED_C if self.muted else state_color

        dpr = self.devicePixelRatioF()
        key = (W, H, static_state_color, dpr, C.BG, C.DARK, C.PRI_GHO)
        if self._static_px is None or self._static_key != key:
            self._rebuild_static_cache(W, H, fw, static_state_color, dpr)
        p.drawPixmap(0, 0, self._static_px)

        r_face = fw * 0.31

        # halo glow: single radial gradient instead of stacked ellipses
        halo_r = r_face * 1.8
        halo_a = max(0, min(255, int(self._halo * 0.85)))
        glow = QRadialGradient(QPointF(cx, cy), halo_r)
        glow.setColorAt(0.0, qcol(accent_color, 0))
        glow.setColorAt(0.55, qcol(accent_color, 0))
        glow.setColorAt(0.8, qcol(accent_color, halo_a // 3))
        glow.setColorAt(1.0, qcol(accent_color, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2))

        # pulse rings
        for pr in self._pulses:
            a   = max(0, int(230 * (1.0 - pr / (fw * 0.74))))
            col = qcol(accent_color, a)
            p.setPen(QPen(col, 1.5)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(cx - pr, cy - pr, pr * 2, pr * 2))

        # spinning arc rings
        for idx, (r_frac, w_r, arc_l, gap) in enumerate(
            [(0.48, 3, 115, 78), (0.40, 2, 78, 55), (0.32, 1, 56, 40)]
        ):
            ring_r = fw * r_frac
            base   = self._rings[idx]
            a_val  = max(0, min(255, int(self._halo * (1.0 - idx * 0.18))))
            col    = qcol(accent_color, a_val)
            p.setPen(QPen(col, w_r)); p.setBrush(Qt.BrushStyle.NoBrush)
            angle = base
            rect  = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
            while angle < base + 360:
                p.drawArc(rect, int(angle * 16), int(arc_l * 16))
                angle += arc_l + gap

        # scanners
        sr = fw * 0.50
        sa = min(255, int(self._halo * 1.5))
        ex = 75 if self.speaking else 44
        p.setPen(QPen(qcol(accent_color, sa), 2.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        srect = QRectF(cx - sr, cy - sr, sr * 2, sr * 2)
        p.drawArc(srect, int(self._scan * 16), int(ex * 16))
        p.setPen(QPen(qcol(accent_color, sa // 2), 1.5))
        p.drawArc(srect, int(self._scan2 * 16), int(ex * 16))

        self._draw_quantum_blueprint(p, W, H, cx, cy, fw, state_color)

        # Optional holographic avatar, drawn as the centrepiece when enabled.
        # Replaces the reactor core visually; everything else (rings, scanners,
        # status text) is unchanged.
        if self._holo_avatar is not None:
            try:
                self._holo_avatar.paint(p, cx, cy, fw * 0.31,
                                        qcol(state_color), qcol(accent_color),
                                        bg=qcol(C.BG))
            except Exception:
                pass
        # tick marks, crosshair and corner brackets live in the static cache

        # particles
        for pt in self._particles:
            a = max(0, min(255, int(pt[4] * 255)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(accent_color, a)))
            p.drawEllipse(QPointF(pt[0], pt[1]), 2.5, 2.5)

        # status text
        sy = cy + fw * 0.40
        if self.muted:
            txt, col = "⊘  MUTED",     qcol(C.MUTED_C)
        elif self.speaking:
            txt, col = "●  SPEAKING",  qcol(state_color)
        elif self.motion_state == "error":
            txt, col = "⚠  ERROR", qcol(state_color)
        elif self.state == "PROCESSING":
            sym = "▷" if self._blink else "▶"
            txt, col = f"{sym}  PROCESSING", qcol(state_color)
        elif self.motion_state == "generating_3d":
            sym = "◌" if self._blink else "◍"
            txt, col = f"{sym}  GENERATING 3D", qcol(state_color)
        elif self.motion_state == "thinking":
            sym = "◈" if self._blink else "◇"
            txt, col = f"{sym}  THINKING",   qcol(state_color)
        elif self.motion_state == "listening":
            sym = "●" if self._blink else "○"
            txt, col = f"{sym}  LISTENING",  qcol(state_color)
        elif self.motion_state == "speaking":
            txt, col = "●  SPEAKING", qcol(state_color)
        else:
            sym = "●" if self._blink else "○"
            txt, col = f"{sym}  {self.state}", qcol(state_color)

        p.setPen(QPen(col, 1))
        p.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        p.drawText(QRectF(0, sy, W, 26), Qt.AlignmentFlag.AlignCenter, txt)

        # waveform — reacts to the real audio level (mic while listening,
        # JARVIS's own voice while speaking). Falls back to a gentle idle
        # ripple when there's no sound. _amp_disp is the smoothed 0–1 level.
        wy = sy + 30
        N, bw = 36, 8
        wx0 = (W - N * bw) / 2
        amp = self._amp_disp
        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(
            QRectF(0, wy - 13, W, 11),
            Qt.AlignmentFlag.AlignCenter,
            "STIMULUS / VOICE INPUT",
        )
        mid = (N - 1) / 2.0
        for i in range(N):
            if self.muted:
                hgt, cl = 2, qcol(C.MUTED_C)
            else:
                env     = (1.0 - abs(i - mid) / mid) ** 0.7      # center-weighted hump
                shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.7)
                idle    = 3.0 + 2.0 * math.sin(self._tick * 0.09 + i * 0.6)
                hgt     = int(max(
                    2,
                    min(
                        24,
                        idle
                        + amp * 22.0 * env * shimmer
                        * self._animation_values["waveform_amplitude"],
                    ),
                ))
                if amp > 0.05:
                    cl = qcol(state_color) if hgt > 12 else qcol(C.PRI_DIM)
                else:
                    cl = qcol(C.BORDER_B)
            p.fillRect(QRectF(wx0 + i * bw, wy + 20 - hgt, bw - 1, hgt), cl)

        p.end()   # end deterministically so the backing store never flushes an active painter

    def _draw_quantum_blueprint(
        self, p: QPainter, W: int, H: int, cx: float, cy: float,
        fw: int, state_color: str,
    ) -> None:
        radius = fw * 0.16
        core_y = cy + fw * 0.015
        top_y = core_y - fw * 0.36
        cylinder_w = fw * 0.27
        cylinder_h = fw * 0.15
        p.save()

        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(
            QRectF(cx - fw * 0.29, top_y - 18, fw * 0.58, 10),
            Qt.AlignmentFlag.AlignCenter,
            "PROJECTION AREA",
        )
        p.setFont(QFont("Courier New", 5))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(
            QRectF(cx - fw * 0.34, top_y - 8, fw * 0.68, 10),
            Qt.AlignmentFlag.AlignCenter,
            self._projection_status,
        )

        p.setPen(QPen(qcol(state_color, 130), 1, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(cx - cylinder_w / 2, top_y), QPointF(cx - cylinder_w / 2, top_y + cylinder_h))
        p.drawLine(QPointF(cx + cylinder_w / 2, top_y), QPointF(cx + cylinder_w / 2, top_y + cylinder_h))
        p.drawEllipse(QRectF(cx - cylinder_w / 2, top_y - cylinder_h * 0.18, cylinder_w, cylinder_h * 0.36))
        p.drawArc(
            QRectF(cx - cylinder_w / 2, top_y + cylinder_h - cylinder_h * 0.18,
                   cylinder_w, cylinder_h * 0.36),
            0, 180 * 16,
        )
        p.drawArc(
            QRectF(cx - cylinder_w / 2, top_y + cylinder_h - cylinder_h * 0.18,
                   cylinder_w, cylinder_h * 0.36),
            180 * 16, 180 * 16,
        )

        glow = QRadialGradient(QPointF(cx, core_y), radius * 1.2)
        glow.setColorAt(0, qcol(state_color, 38))
        glow.setColorAt(0.72, qcol(state_color, 16))
        glow.setColorAt(1, qcol(state_color, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(cx - radius * 1.2, core_y - radius * 1.2,
                             radius * 2.4, radius * 2.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(state_color, 210), 1.2))
        p.drawEllipse(QRectF(cx - radius, core_y - radius, radius * 2, radius * 2))
        for latitude in (-0.62, -0.32, 0, 0.32, 0.62):
            half_width = radius * math.sqrt(1 - latitude * latitude)
            ellipse_h = max(2.0, radius * (0.19 if latitude else 0.28))
            p.setPen(QPen(qcol(state_color, 185 if latitude == 0 else 110), 1))
            p.drawEllipse(QRectF(
                cx - half_width, core_y + radius * latitude - ellipse_h / 2,
                half_width * 2, ellipse_h,
            ))
        for longitude in (0.42, 0.72, 1.0):
            p.setPen(QPen(qcol(state_color, 120), 1))
            p.drawEllipse(QRectF(
                cx - radius * longitude, core_y - radius,
                radius * 2 * longitude, radius * 2,
            ))

        pad_y = core_y + radius * 1.55
        pad_w = fw * 0.29
        p.setPen(QPen(qcol(state_color, 180), 1))
        p.drawEllipse(QRectF(cx - pad_w / 2, pad_y - fw * 0.025, pad_w, fw * 0.05))
        p.setPen(QPen(qcol(state_color, 145), 1))
        p.drawEllipse(QRectF(cx - pad_w * 0.34, pad_y - fw * 0.014,
                             pad_w * 0.68, fw * 0.028))
        p.drawLine(
            QPointF(cx - pad_w / 2, pad_y),
            QPointF(cx - pad_w / 2, pad_y + fw * 0.025),
        )
        p.drawLine(
            QPointF(cx + pad_w / 2, pad_y),
            QPointF(cx + pad_w / 2, pad_y + fw * 0.025),
        )
        p.drawArc(
            QRectF(cx - pad_w / 2, pad_y, pad_w, fw * 0.05), 180 * 16, 180 * 16
        )
        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        p.drawText(
            QRectF(cx - pad_w / 2, pad_y + fw * 0.025, pad_w, 10),
            Qt.AlignmentFlag.AlignCenter,
            "QUANTUM CORE / PROJECTION PAD",
        )

        side_y = 20
        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        p.drawText(QRectF(12, side_y, fw * 0.31, 10),
                   Qt.AlignmentFlag.AlignLeft, "STIMULUS / VOICE")
        p.setPen(QPen(qcol(C.PRI, 110), 1))
        p.drawLine(QPointF(12, side_y + 13), QPointF(cx - radius, core_y - radius * 0.45))
        wave_x = 12.0
        wave_y = side_y + 22
        wave_color = self._animation_values["core_color"]
        for index in range(12):
            envelope = 0.4 + 0.6 * math.sin(index * 0.58 + self._tick * 0.12)
            bar_h = 2 + int(
                envelope
                * (3 + self._amp_disp * 9 * self._animation_values["waveform_amplitude"])
            )
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(wave_color, 185 if self._amp_disp > 0.02 else 90)))
            p.drawRect(QRectF(wave_x + index * 5, wave_y - bar_h / 2, 3, bar_h))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        gpu_text = f"GPU {self._gpu_percent:.0f}%" if self._gpu_percent >= 0 else "GPU N/A"
        p.drawText(
            QRectF(W - fw * 0.33, side_y, fw * 0.31, 10),
            Qt.AlignmentFlag.AlignRight,
            f"REACTION / {gpu_text}",
        )
        p.setFont(QFont("Courier New", 5))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(
            QRectF(W - fw * 0.33, side_y + 10, fw * 0.31, 10),
            Qt.AlignmentFlag.AlignRight,
            f"CPU {self._cpu_percent:.0f}%  VRAM N/A",
        )
        p.setPen(QPen(qcol(C.ACC, 110), 1))
        p.drawLine(QPointF(W - 12, side_y + 24),
                   QPointF(cx + radius, core_y - radius * 0.45))
        p.restore()

class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(38)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        self._value = max(0.0, min(100.0, pct))
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER_A), 1))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 4, 4)

        if self._value > 85:
            bar_col = qcol(C.RED)
        elif self._value > 65:
            bar_col = qcol(C.ACC)
        else:
            bar_col = qcol(self._color)

        # HUD Circular Gauge
        cx, cy = 24, H / 2
        r = 14
        
        # Sfondo anello
        p.setPen(QPen(qcol(C.BAR_BG), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Valore anello
        if self._value > 0:
            p.setPen(QPen(bar_col, 3))
            span_angle = int(-self._value * 3.6 * 16)
            # In Qt, 0 è ore 3, 90 è ore 12.
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 90 * 16, span_angle)

        # Centro glow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(bar_col.name(), 150)))
        p.drawEllipse(QPointF(cx, cy), 3, 3)

        # Etichetta (Label)
        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(48, 4, 50, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        # Valore (Text)
        p.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(48, 18, W - 54, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._text)

        p.end()


class HudGauge(QWidget):
    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0
        self._text = "N/A"
        self.setFixedSize(82, 70)

    def set_value(self, pct: float, text: str) -> None:
        self._value = max(0.0, min(100.0, float(pct)))
        self._text = str(text)[:8]
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy, radius = self.width() / 2, 22.0, 15.0
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(C.BORDER_A), 3))
        p.drawEllipse(QPointF(cx, cy), radius, radius)
        if self._value:
            p.setPen(QPen(qcol(self._color), 3))
            p.drawArc(
                QRectF(cx - radius, cy - radius, radius * 2, radius * 2),
                90 * 16, -int(self._value * 3.6 * 16),
            )
        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT), 1))
        p.drawText(QRectF(1, 16, self.width() - 2, 12),
                   Qt.AlignmentFlag.AlignCenter, self._text)
        p.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        p.drawText(QRectF(0, 45, self.width(), 15),
                   Qt.AlignmentFlag.AlignCenter, self._label)
        p.end()


class _NullLog:
    """No-op stand-in for the removed ACTIVITY LOG dock.

    JARVIS VII removed the SYS MONITOR and ACTIVITY LOG panels (the HTML HUD
    already provides them). Dozens of call sites still do `self._log.append_log(...)`;
    this object absorbs those calls so they don't crash. It keeps no state and
    renders nothing.
    """
    def __init__(self):
        self._ai_name_lc = "jarvis"

    def append_log(self, text: str):  # noqa: D401
        pass


class _NullInput:
    """No-op stand-in for the removed COMMAND INPUT field (HTML HUD has chat)."""
    def text(self) -> str:
        return ""

    def setText(self, _text: str) -> None:
        pass

    def clear(self) -> None:
        pass

    def setFocus(self) -> None:
        pass


class _NullDropZone:
    """No-op stand-in for the removed FILE UPLOAD drop zone."""
    def current_file(self):
        return None


class _NullLabel:
    """No-op stand-in for labels living in removed panels."""
    def setText(self, _text: str) -> None:
        pass

    def clear(self) -> None:
        pass

    def hide(self) -> None:
        pass

    def show(self) -> None:
        pass


class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(QFont("Courier New", 9))
        self.setStyleSheet(f"""
            QTextEdit {{
                background: {C.PANEL};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 4px;
                padding: 6px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG};
                width: 8px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 4px;
                min-height: 20px;
            }}
        """)
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._ai_name_lc = "jarvis"   # updated when assistant name changes
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        _ai_pfx = f"{self._ai_name_lc}:"
        
        icon = "⚡"
        if   tl.startswith("you:"):                              self._tag = "you"; icon = "👤"
        elif tl.startswith(_ai_pfx) or tl.startswith("jarvis:"): self._tag = "ai"; icon = "🤖"
        elif tl.startswith("file:"):                             self._tag = "file"; icon = "📄"
        elif "err" in tl:                                        self._tag = "err"; icon = "❌"
        else:                                                    self._tag = "sys"; icon = "⚙️"
        
        self._text = f"{icon} {self._text}"
        self._tmr.start(33)   # 30 Hz: finer ticks only add layout work

    def _step(self):
        if self._pos < len(self._text):
            # ~60 chars/s for a lone line, more as lines queue up so bursts never lag behind
            ch  = self._text[self._pos:self._pos + min(200, 2 + 8 * len(self._queue))]
            cur = self.textCursor()
            fmt = cur.charFormat()
            col = {
                "you":  qcol(C.WHITE),
                "ai":   qcol(C.PRI),
                "err":  qcol(C.RED),
                "file": qcol(C.GREEN),
                "sys":  qcol(C.ACC2),
            }.get(self._tag, qcol(C.TEXT))
            fmt.setForeground(QBrush(col))
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(ch, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += len(ch)
        else:
            self._tmr.stop()
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(20, self._next)

from ui_components.connections_dialog import (
    _OAuthCredentialTestThread,
    _PublicApisQueryThread,
)
from ui_components.overlays import (
    _EXT_TO_CAT,
    _FILE_ICONS,
    ClipboardPanel,
    ConfirmBanner,
    FileDropZone,
    HudDock,
    MemoryOverlay,
    PluginManagerOverlay,
    _CameraPreview,
    _DropCanvas,
    _file_category,
    _fmt_size,
    _HudOverlay,
)
from ui_components.settings_dialog import (
    AudioDeviceOverlay,
    CustomizeOverlay,
    HueWheel,
    RemoteKeyOverlay,
    SetupOverlay,
)


class MainWindow(QMainWindow):
    _log_sig          = pyqtSignal(str)
    _state_sig        = pyqtSignal(str)
    _generation_status_sig = pyqtSignal(str)
    _generation_elapsed_sig = pyqtSignal(int)
    _generation_fallback_sig = pyqtSignal(object)
    _content_hide_sig = pyqtSignal(str)      # title prefix of the content panel to close
    _content_sig      = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _hud_browser_sig  = pyqtSignal(str)
    _native_study_board_sig = pyqtSignal(dict)
    _native_hud_cmd_sig = pyqtSignal(dict)
    _reconfig_sig     = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig       = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig   = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig    = pyqtSignal(bytes)      # live camera frame → HUD area
    _clipboard_sig    = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig      = pyqtSignal(str, str, str)   # (key, title, detail)
    _confirm_hide_sig = pyqtSignal(str)
    _widget_sig       = pyqtSignal(dict)       # (spec) — generic widget bus, thread-safe
    _gev_send_sig     = pyqtSignal(str)
    _gev_show_sig = pyqtSignal()
    _gev_chrome_show_sig = pyqtSignal()
    _gev_chrome_expand_sig = pyqtSignal(bool)
    _gev_chat_message_sig = pyqtSignal(str, str)
    _gev_chrome_result_sig = pyqtSignal(bool, str, str)
    _gemini_chat_sig  = pyqtSignal()
    _streaming_play_confirm_sig = pyqtSignal(str, object)
    _dependency_install_confirm_sig = pyqtSignal(str, object)
    _browser_open_sig = pyqtSignal(str)
    _task_browser_open_sig = pyqtSignal(str, str, object)
    _task_browser_close_sig = pyqtSignal(str)
    _browser_close_sig = pyqtSignal()
    _browser_key_sig = pyqtSignal(str)
    _browser_click_sig = pyqtSignal(str)
    _browser_read_page_sig = pyqtSignal(str)
    _browser_stop_reading_sig = pyqtSignal()
    _page_reader_audio_sig = pyqtSignal(bool)
    _wake_word_setup_result_sig = pyqtSignal(bool, str)
    _system_sig       = pyqtSignal(str)        # action from the HUD SISTEMA tab
    _dictation_result_sig = pyqtSignal(bool, str)
    _dictation_busy_sig = pyqtSignal(bool)
    _focus_mode_sig = pyqtSignal(bool)
    _workspace_sig = pyqtSignal(str)
    _panel_sig = pyqtSignal(str, bool)
    _float_sig = pyqtSignal(str, int)        # (panel, -1 toggle / 0 dock / 1 float)
    _restore_layout_sig = pyqtSignal()
    _viewer_show_sig = pyqtSignal(bool)
    _viewer_call_sig = pyqtSignal(str, str)
    _phone_connected_sig = pyqtSignal()
    _muted_sig = pyqtSignal(bool)
    _quit_sig = pyqtSignal()
    _glance_sig = pyqtSignal(float, float, float)

    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path
        self._dictation_active = False
        self._gev_ready_evt = threading.Event()
        self._gev_load_started = False
        self._gev_retry_count = 0
        self._gev_max_retries = 15
        self._gev_retry_timer = QTimer(self)
        self._gev_retry_timer.setSingleShot(True)
        self._gev_retry_timer.setInterval(1000)
        self._gev_retry_timer.timeout.connect(self._retry_gev_load)
        self._gev_tab_open = False
        self._gev_previous_content_visible = False
        self._gev_previous_split_sizes: list[int] = []
        self._gev_message_dispatch = None
        self._gemini_chat_window: GeminiChatWindow | None = None
        self._gemini_chat_panel: GeminiChatPanel | None = None
        self._browser_automation = BrowserAutomation()
        self._gemini_previous_widget: QWidget | None = None
        self._task_browser_dialog: QDialog | None = None
        self._task_browser_tabs: QTabWidget | None = None
        self._task_browser_views: list[QWebEngineView] = []
        self._task_browser_active: dict[str, QWebEngineView] = {}
        self._task_browser_view_tasks: dict[QWebEngineView, str] = {}
        self._task_browser_futures: dict[
            str, tuple[asyncio.AbstractEventLoop, asyncio.Future[str]]
        ] = {}
        self._gev_view_state = {
            "camera": {
                "lat": 0,
                "lon": 0,
                "altitude_m": 800_000,
                "heading_deg": 0,
                "pitch_deg": -90,
            },
            "layers": [],
            "style": None,
            "map": None,
            "follow": None,
            "annotations": [],
        }
        self._viewer3d = None
        self._viewer3d_loaded = False
        self._viewer3d_pending: list = []
        self._viewer3d_hover_state: dict = {"name": "", "text": ""}
        self._viewer3d_models: dict = {}
        self._viewer3d_active: str = ""
        self._viewer3d_look: dict = {}
        self._viewer3d_last_error: str = ""
        self._viewer3d_shot = None

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or "IRIS").strip()
        _display = self._assistant_name.upper()

        # Kayıtlı UI rengini panel/stylesheet'ler kurulmadan ÖNCE uygula
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)

        self.setWindowTitle("JARVIS VII · IRIS")
        self.setObjectName("jarvisMainWindow")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)
        self._reduced_motion = os.environ.get("JARVIS_REDUCED_MOTION") == "1"
        self._title_glow: QPropertyAnimation | None = None
        self._scanline: ScanlineOverlay | None = None

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop JARVIS mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_input_mode_change = None
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by JarvisLive
        self.get_connectors = None
        self.begin_connector_oauth = None
        self.save_connector_oauth_credentials = None
        self.save_connector_token = None
        self.test_connector_oauth = None
        self._oauth_test_workers: set[QThread] = set()
        self.grant_connector_scopes = None
        self.set_connector_scopes = None
        self.revoke_connector = None
        self.get_public_apis_status = None
        self.activate_public_apis = None
        self.query_public_apis = None
        self._public_apis_workers: set[QThread] = set()
        self.get_hud_runtime  = None   # callable: () -> runtime telemetry, set by JarvisLive
        self._muted            = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None
        self._wake_word_setup_active = False
        self._generation_backend = ""
        self._generation_started_at = 0.0
        self._generation_elapsed = 0

        central = QWidget()
        central.setObjectName("jarvisCentralWidget")
        self.setCentralWidget(central)
        self._apply_theme()

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._panel_state = PanelState()
        self._header_panel = self._build_header()
        root.addWidget(self._header_panel)
        self._title_glow = start_pulsing_glow(
            self._title_lbl, C.PRI, reduced_motion=self._reduced_motion
        )

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._scanline = ScanlineOverlay(
            self.hud, C.PRI, reduced_motion=self._reduced_motion
        )
        self._content_panel = self._build_content_panel()

        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  CAMERA FEED")
        _cam_title.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  CLOSE")
        _cam_x.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""
            QPushButton {{
                color: {C.TEXT_DIM}; background: transparent;
                border: none; padding: 2px 6px;
            }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # Stack: animated HUD fallback, camera, GEV, embedded browser HUD
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)

        self._gev_stack = QStackedWidget()
        self._gev_placeholder = QWidget()
        gev_placeholder_layout = QVBoxLayout(self._gev_placeholder)
        gev_placeholder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gev_placeholder_label = QLabel("GEV NON CARICATO")
        self._gev_placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._gev_placeholder_label.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: #000308; font-family: 'Courier New';"
        )
        gev_placeholder_layout.addWidget(self._gev_placeholder_label)
        gev_placeholder_home = QPushButton("← JARVIS HOME")
        gev_placeholder_home.clicked.connect(self.hide_gev_tab)
        gev_placeholder_layout.addWidget(
            gev_placeholder_home, alignment=Qt.AlignmentFlag.AlignCenter
        )
        self._gev_view = QWebEngineView()
        self._gev_page = _GEVWebEnginePage(self._gev_view, self._on_gev_message)
        self._gev_view.setPage(self._gev_page)
        self._gev_view.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._gev_view.loadFinished.connect(self._on_gev_load_finished)
        self._gev_stack.addWidget(self._gev_placeholder)
        self._gev_workspace = QWidget()
        gev_layout = QVBoxLayout(self._gev_workspace)
        gev_layout.setContentsMargins(0, 0, 0, 0)
        gev_layout.setSpacing(0)
        gev_toolbar = QWidget()
        gev_toolbar.setStyleSheet(
            f"background: {C.DARK}; border-bottom: 1px solid {C.BORDER};"
        )
        gev_toolbar_layout = QHBoxLayout(gev_toolbar)
        gev_toolbar_layout.setContentsMargins(8, 4, 8, 4)
        gev_home_button = QPushButton("← JARVIS HOME")
        gev_home_button.setToolTip("Return to the JARVIS home screen")
        gev_home_button.clicked.connect(self.hide_gev_tab)
        gev_toolbar_layout.addWidget(gev_home_button)
        self._gev_chrome_toggle = QPushButton("●")
        self._gev_chrome_toggle.setAccessibleName("Chrome panel visibility")
        self._gev_chrome_toggle.setCheckable(True)
        self._gev_chrome_toggle.setToolTip("Show or hide the Chrome panel")
        self._gev_chrome_toggle.setFixedSize(26, 26)
        self._gev_chrome_toggle.setStyleSheet(
            f"QPushButton {{ color: {C.TEXT_DIM}; padding: 0; }}"
            f"QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; }}"
        )
        gev_toolbar_layout.addWidget(self._gev_chrome_toggle)
        self._gev_chat_toggle = QPushButton("●")
        self._gev_chat_toggle.setAccessibleName("Chat panel visibility")
        self._gev_chat_toggle.setCheckable(True)
        self._gev_chat_toggle.setToolTip("Show or hide the chat panel")
        self._gev_chat_toggle.setFixedSize(26, 26)
        self._gev_chat_toggle.setStyleSheet(
            f"QPushButton {{ color: {C.TEXT_DIM}; padding: 0; }}"
            f"QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; }}"
        )
        gev_toolbar_layout.addWidget(self._gev_chat_toggle)
        gev_map_button = QPushButton("3D MAP")
        gev_map_button.setToolTip("Show the Cesium God’s Eye View map")
        gev_map_button.clicked.connect(lambda: self.load_gev())
        gev_toolbar_layout.addWidget(gev_map_button)
        gemini_button = QPushButton("GEMINI CHAT")
        gemini_button.setToolTip(
            "Open the separate Gemini chat; JARVIS remains the GEV command chat."
        )
        gemini_button.clicked.connect(self._show_gemini_chat)
        gev_toolbar_layout.addWidget(gemini_button)
        gev_toolbar_layout.addStretch()
        gev_layout.addWidget(gev_toolbar)
        gev_content = QSplitter(Qt.Orientation.Horizontal)
        self._gev_view_stack = QStackedWidget()
        self._gev_chrome_panel = self._build_gev_chrome_panel()
        self._gev_view_stack.addWidget(self._gev_chrome_panel)
        self._gev_view_stack.addWidget(self._gev_view)
        self._gev_view_stack.setCurrentWidget(self._gev_chrome_panel)
        gev_content.addWidget(self._gev_view_stack)
        chat_cls = globals().get("GevJarvisChat") or __getattr__("GevJarvisChat")
        self._gev_jarvis_chat = chat_cls()
        self._gev_jarvis_chat.commandSubmitted.connect(
            self._submit_gev_jarvis_command
        )
        self._gev_jarvis_chat.setMinimumWidth(280)
        self._gev_jarvis_chat.setMaximumWidth(420)
        gev_content.addWidget(self._gev_jarvis_chat)
        gev_content.setCollapsible(0, False)
        gev_content.setCollapsible(1, True)
        gev_content.setStretchFactor(0, 1)
        gev_content.setStretchFactor(1, 0)
        gev_content.setSizes([max(1, gev_content.width() - 340), 340])
        gev_layout.addWidget(gev_content, stretch=1)
        gev_content_settings = QSettings("JarvisVII", "GEV")
        chrome_visible = gev_content_settings.value(
            "chrome_visible", True, type=bool
        )
        chat_visible = gev_content_settings.value("chat_visible", True, type=bool)
        self._gev_panel_visibility = {
            "chrome": chrome_visible,
            "chat": chat_visible,
        }
        self._gev_chrome_toggle.setChecked(chrome_visible)
        self._gev_chat_toggle.setChecked(chat_visible)
        self._gev_chrome_toggle.toggled.connect(
            lambda visible: self._set_gev_panel_visible(
                "chrome", visible, gev_content
            )
        )
        self._gev_chat_toggle.toggled.connect(
            lambda visible: self._set_gev_panel_visible(
                "chat", visible, gev_content
            )
        )
        self._gev_view_stack.setVisible(chrome_visible)
        self._gev_jarvis_chat.setVisible(chat_visible)
        self._gev_panel_splitter = gev_content
        self._gev_content_splitter = gev_content
        self._gev_chrome_expanded = False
        QTimer.singleShot(0, self._apply_gev_content_sizes)
        self._gev_stack.addWidget(self._gev_workspace)
        self._gev_stack.setCurrentWidget(self._gev_placeholder)
        self._hud_cam_stack.addWidget(self._gev_stack)

        self._hud_browser_view = QWebEngineView()
        self._hud_browser_view.setPage(_HudBrowserPage(self._hud_browser_view))
        self._hud_browser_view.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._hud_browser_view.loadFinished.connect(
            self._on_hud_browser_load_finished
        )
        self._hud_browser_view.renderProcessTerminated.connect(
            self._on_hud_render_process_terminated
        )
        self._hud_browser_requested = False
        self._hud_browser_loaded = False
        self._hud_cam_stack.addWidget(self._hud_browser_view)
        self._hud_browser_view.page().setBackgroundColor(QColor(C.BG))

        from ui_components.hud_host import use_html_hud
        from ui_components.native_hud import NativeJarvisHud
        from ui_components.native_whiteboard import NativeStudyWhiteboard

        use_hybrid_flag = str(os.environ.get("JARVIS_HYBRID_CENTER", "") or "").strip().casefold()
        self._native_hud = NativeJarvisHud(
            on_send_text=self._send_native_text,
            on_system_action=self._system_action,
            use_html_center=(use_hybrid_flag in {"1", "true", "yes", "on"}),
        )
        self._hud_cam_stack.addWidget(self._native_hud)
        self._native_whiteboard = NativeStudyWhiteboard(
            on_close=self._close_native_whiteboard
        )
        self._hud_cam_stack.addWidget(self._native_whiteboard)
        self._hud_cam_stack.setCurrentWidget(
            self._hud_browser_view if use_html_hud() else self._native_hud
        )

        self._browser_panel = self._build_browser_panel()
        self._browser_return_widget: QWidget | None = None
        self._browser_is_open = False
        # Keep the HUD chat mounted when the integrated browser is opened.
        self._browser_split = QSplitter(Qt.Orientation.Horizontal)
        self._browser_split.addWidget(self._hud_cam_stack)
        self._browser_split.addWidget(self._browser_panel)
        self._browser_split.setStretchFactor(0, 3)
        self._browser_split.setStretchFactor(1, 2)
        self._browser_split.setCollapsible(0, False)
        self._browser_panel.hide()
        self._main_content_stack = QStackedWidget()
        self._main_content_stack.addWidget(self._browser_split)
        try:
            panel_cls = globals().get("GeminiChatPanel") or __getattr__("GeminiChatPanel")
            self._gemini_chat_panel = panel_cls()
            self._gemini_chat_panel.closeRequested.connect(
                self._close_gemini_chat
            )
            self._main_content_stack.addWidget(self._gemini_chat_panel)
        except Exception as exc:
            self._gemini_chat_panel = None
            print(
                f"[JARVIS] Gemini chat panel unavailable; fallback enabled: {exc}",
                flush=True,
            )
        self._main_content_stack.setCurrentWidget(self._browser_split)

        # GEV checks this flag with strict boolean equality during module startup.
        embed_script = QWebEngineScript()
        embed_script.setName("jarvis-gev-inline-bridge")
        embed_script.setInjectionPoint(
            QWebEngineScript.InjectionPoint.DocumentCreation
        )
        embed_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        embed_script.setSourceCode(
            "window.GEV_EMBED_INLINE = true;"
            "window.addEventListener('message', event => {"
            " const data = event.data;"
            " if (data && typeof data.type === 'string' && data.type.startsWith('gev:'))"
            "  console.log('GEV_MSG:' + JSON.stringify(data));"
            "});"
        )
        self._gev_page.scripts().insert(embed_script)

        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{
                background: {C.BORDER};
                height: 4px;
            }}
            QSplitter::handle:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._center_split.addWidget(self._main_content_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        body.addWidget(self._center_split, stretch=5)

        root.addLayout(body, stretch=1)
        self._footer_panel = self._build_footer()
        root.addWidget(self._footer_panel)
        self._header_panel.hide()
        self._content_panel.hide()
        self._footer_panel.hide()
        # ACTIVITY LOG dock removed: absorb append_log calls with a no-op.
        self._log = _NullLog()
        # INPUT dock removed (file upload / command input / task runner live in
        # the HTML HUD): absorb references with no-op stand-ins.
        self._input = _NullInput()
        self._drop_zone = _NullDropZone()
        self._file_hint = _NullLabel()
        self._generation_status_label = _NullLabel()
        self._build_docks()

        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._update_autostart_btn(self._check_autostart())
        # Morning briefing removed (JARVIS VII): no brief button to update.

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        # SYS MONITOR dock removed: no metrics timer.
        self._generation_tmr = QTimer(self)
        self._generation_tmr.timeout.connect(self._tick_generation_status)

        self._log_sig.connect(self._on_log_message)
        self._state_sig.connect(self._apply_state)
        self._generation_status_sig.connect(self._set_generation_status)
        self._generation_elapsed_sig.connect(self._set_generation_elapsed)
        self._generation_fallback_sig.connect(self._handle_generation_fallback)
        self.hud.animationChanged.connect(self._viewer3d_set_hud_state)
        self._hud_reload_timer = QTimer(self)
        self._hud_reload_timer.setInterval(250)
        self._hud_reload_timer.timeout.connect(self.hud.poll_hud_reload)
        self._hud_reload_timer.start()
        self._content_sig.connect(self._show_content)
        self._hud_browser_sig.connect(self._load_hud_browser)
        self._native_study_board_sig.connect(self._on_native_study_board_command)
        self._native_hud_cmd_sig.connect(self._on_native_hud_command)
        self._content_hide_sig.connect(self._hide_content_if)
        self._widget_sig.connect(self._on_widget)
        self._gev_send_sig.connect(self._on_gev_send)
        self._gev_show_sig.connect(self.show_gev_tab)
        self._gev_chrome_show_sig.connect(self.show_gev_chrome)
        self._gev_chrome_expand_sig.connect(self.set_gev_chrome_expanded)
        self._gev_chat_message_sig.connect(self._on_gev_chat_message)
        self._gev_chrome_result_sig.connect(self._on_gev_chrome_result)
        self._gemini_chat_sig.connect(self._show_gemini_chat)
        self._streaming_play_confirm_sig.connect(
            self._confirm_streaming_play_on_ui_thread
        )
        self._dependency_install_confirm_sig.connect(
            self._confirm_dependency_install_on_ui_thread
        )
        self._browser_open_sig.connect(self._open_url_in_webview)
        self._task_browser_open_sig.connect(self._open_task_browser)
        self._task_browser_close_sig.connect(self._cancel_task_browser)
        self._browser_close_sig.connect(self.close_browser)
        self._focus_mode_sig.connect(self.set_focus_mode)
        self._workspace_sig.connect(self.apply_workspace)
        self._panel_sig.connect(self.set_panel_visible)
        self._float_sig.connect(self._on_float_sig)
        self._restore_layout_sig.connect(self.restore_layout)
        self._viewer_show_sig.connect(self.show_viewer3d)
        self._viewer_call_sig.connect(self.viewer3d_call)
        self._phone_connected_sig.connect(self.notify_phone_connected)
        self._muted_sig.connect(self._set_muted_from_signal)
        self._quit_sig.connect(self.close)
        self._glance_sig.connect(self.hud.glance)
        self._browser_key_sig.connect(self._press_key_in_webview)
        self._browser_click_sig.connect(self._click_link_in_webview)
        self._browser_read_page_sig.connect(self._read_page_aloud)
        self._browser_stop_reading_sig.connect(self._stop_page_reading)
        self._wake_word_setup_result_sig.connect(self._on_wake_word_setup_result)
        self._dictation_result_sig.connect(self._on_dictation_result)
        self._dictation_busy_sig.connect(self._set_dictation_busy)
        self._system_sig.connect(self._system_action)
        self._page_read_pending = False
        self._page_reader = PageSpeechWorker(
            on_error=self._log_sig.emit,
            on_started=self._page_reader_started,
            on_finished=self._page_reader_finished,
        )
        # Widget system state
        self._active_widgets: dict[str, QWidget] = {}
        self._toast_timers:   dict[str, QTimer]  = {}
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._cam_stop = threading.Event()
        self._cam_lock = threading.Lock()
        self._cam_thread: threading.Thread | None = None
        self._ready_evt = threading.Event()
        self._closing = False

        # Camera preview overlay (child of central widget, positioned in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())

        # Clipboard panel (child of central widget, bottom-center)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        self._overlay: SetupOverlay | None = None
        self._ready = self._check_config()
        if self._ready:
            self._ready_evt.set()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._do_interrupt)
        sc_focus = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        sc_focus.activated.connect(lambda: self.set_focus_mode(not self._focus_mode))
        self._load_saved_layout()
        self._layout_timer = QTimer(self)
        self._layout_timer.timeout.connect(self._persist_layout)
        self._layout_timer.start(5000)

    # --- Dock layout ---------------------------------------------------------
    # JARVIS VII: all docks removed — SYS MONITOR, ACTIVITY LOG and INPUT
    # (file upload / command input / task runner) are provided by the HTML HUD.
    _DOCK_TITLES: dict[str, str] = {}
    _pre_focus = None
    _last_saved_layout = b""

    def _build_docks(self) -> None:
        self.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
        )
        self._docks: dict[str, HudDock] = {}
        self._dock_floating = {name: False for name in DOCKS}
        self._default_state = self.saveState(LAYOUT_VERSION)
        self._header_panel.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._header_panel.customContextMenuRequested.connect(
            lambda pos: self._layout_menu().exec(self._header_panel.mapToGlobal(pos))
        )

    def _layout_menu(self) -> QMenu:
        menu = QMenu(self)
        for name in DOCKS:
            action = menu.addAction(self._DOCK_TITLES[name].lstrip("◈▸ ").title())
            action.setCheckable(True)
            action.setChecked(self._panel_state.visible(name))
            action.toggled.connect(lambda checked, n=name: self.set_panel_visible(n, checked))
        menu.addSeparator()
        menu.addAction("Ripristina layout", self.restore_layout)
        return menu

    def createPopupMenu(self) -> QMenu:
        return self._layout_menu()

    def _on_dock_closed(self, name: str) -> None:
        self._pre_focus = None
        self._panel_state.set_visible(name, False)

    def _on_float_sig(self, panel: str, mode: int) -> None:
        self.float_panel(panel, None if mode < 0 else bool(mode))

    def float_panel(self, panel: str, floating: bool | None = None) -> None:
        """Tear a dock off into its own window (or put it back). A hidden dock is shown first."""
        for name in resolve(panel):
            dock = self._docks.get(name)
            if dock is None:
                raise ValueError(f"'{name}' is not a dock; docks are: {', '.join(DOCKS)}.")
            target = (not dock.isFloating()) if floating is None else bool(floating)
            if target and not self._panel_state.visible(name):
                self._pre_focus = None
                self._panel_state.set_visible(name, True)
                dock.setVisible(True)
            dock.setFloating(target)

    def restore_layout(self) -> None:
        """Back to the original arrangement: all docks shown, docked, in their default place."""
        self._pre_focus = None
        for dock in self._docks.values():
            dock.setFloating(False)
        self.restoreState(self._default_state, LAYOUT_VERSION)
        self._panel_state.apply_workspace("full")
        self._render_panels()

    def _layout_snapshot(self) -> dict:
        return {
            "qt_state": bytes(self.saveState(LAYOUT_VERSION)),
            "geometry": bytes(self.saveGeometry()),
            "panels": self._panel_state.snapshot(),
            "workspace": self._panel_state.workspace,
            "floating": dict(self._dock_floating),
        }

    def _persist_layout(self, force: bool = False) -> None:
        """Save only when something changed; skipped while focus mode has the docks hidden."""
        if self._pre_focus is not None or self._panel_state.workspace == "focus":
            return
        snap = self._layout_snapshot()
        fingerprint = repr(sorted(snap.items(), key=lambda kv: kv[0])).encode()
        if not force and fingerprint == self._last_saved_layout:
            return
        try:
            save_layout(layout_path(), **snap)
            self._last_saved_layout = fingerprint
        except OSError as exc:
            self._log_sig.emit(f"UI: salvataggio layout non riuscito: {exc}")

    def _load_saved_layout(self) -> None:
        data = load_layout(layout_path())
        if data is None:
            return
        problems = layout_anomalies(data)
        if problems:
            self._log_sig.emit(f"UI: layout salvato anomalo ({', '.join(problems)}): uso il default")
            self.restore_layout()
            return
        self.restoreGeometry(data["geometry"])
        if not self.restoreState(data["qt_state"], LAYOUT_VERSION):
            self.restoreState(self._default_state, LAYOUT_VERSION)
        workspace = data["workspace"]
        self._panel_state.restore(data["panels"], "custom" if workspace == "focus" else workspace)
        self._render_panels()
        self._last_saved_layout = repr(
            sorted(self._layout_snapshot().items(), key=lambda kv: kv[0])
        ).encode()

    @property
    def _focus_mode(self) -> bool:
        return self._panel_state.workspace == "focus"

    def set_focus_mode(self, active: bool) -> None:
        """Hide the docks so only the central HUD stays visible; leaving brings them back as they were."""
        if active:
            self.apply_workspace("focus")
        elif self._pre_focus is not None and self._panel_state.workspace == "focus":
            visible, workspace, content_shown = self._pre_focus
            self._pre_focus = None
            self._panel_state.restore(visible, workspace)
            self._render_panels()
            # The content panel opens on demand, so give back exactly what was on screen
            self._content_panel.setVisible(content_shown and visible["content"])
        else:
            self.apply_workspace("full")

    def apply_workspace(self, name: str) -> None:
        was_focus = self._panel_state.workspace == "focus"
        before = (
            self._panel_state.snapshot(), self._panel_state.workspace,
            self._content_panel.isVisible(),
        )
        self._panel_state.apply_workspace(name)
        if self._panel_state.workspace == "focus":
            if not was_focus:
                self._pre_focus = before
        else:
            self._pre_focus = None
        self._render_panels()
        if name == "recon":
            self.show_viewer3d(True)

    def set_panel_visible(self, panel: str, visible: bool) -> None:
        self._pre_focus = None
        self._panel_state.set_visible(panel, visible)
        self._render_panels()

    _viewer3d = None
    _viewer3d_loaded = False

    def _viewer3d_ensure(self):
        if self._viewer3d is None:
            view = QWebEngineView()
            page = _ViewerPage(view)
            self._viewer3d_bridge = ViewerBridge(view)
            self._viewer3d_bridge.hoverChanged.connect(self._viewer3d_set_hover)
            self._viewer3d_bridge.viewerEvent.connect(self._viewer3d_on_event)
            self._viewer3d_channel = QWebChannel(page)
            self._viewer3d_channel.registerObject("bridge", self._viewer3d_bridge)
            page.setWebChannel(self._viewer3d_channel)
            view.setPage(page)
            # The page is our own local file; it must read models/*.glb beside it.
            view.settings().setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
            )
            view.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
            view.loadFinished.connect(self._viewer3d_on_loaded)
            self._viewer3d_pending = []
            view.load(QUrl.fromLocalFile(
                str(BASE_DIR / "assets" / "viewer3d" / "index.html")
            ))
            self._hud_cam_stack.addWidget(view)
            self._viewer3d = view
        return self._viewer3d

    _LOOK_COMMANDS = ("setLighting", "setMaterialStyle")
    _viewer3d_active: str = ""
    _viewer3d_last_error: str = ""
    _viewer3d_shot = None  # {"event": threading.Event, "path": str, "error": str} while a screenshot is awaited

    def _viewer3d_on_event(self, name: str, payload: dict) -> None:
        """Events from viewer.js (QWebChannel), already whitelisted and size-checked."""
        from core.viewer3d import save_screenshot
        if name == "modelLoaded":
            self._viewer3d_models = {**self._viewer3d_models, str(payload.get("id")): payload}
            self._viewer3d_active = str(payload.get("id"))
            self.hud.set_projection_status(f"MODEL READY / {payload.get('id', '')}")
            self.show_viewer3d(True)
            if self._viewer3d_loaded:
                for look_script in self._viewer3d_look.values():
                    self._viewer3d.page().runJavaScript(look_script)
        elif name == "modelRemoved":
            self._viewer3d_models = {k: v for k, v in self._viewer3d_models.items() if k != payload.get("id")}
            if self._viewer3d_active == str(payload.get("id")):
                self._viewer3d_active = next(reversed(self._viewer3d_models), "")
            self.hud.set_projection_status(
                f"MODEL READY / {self._viewer3d_active}"
                if self._viewer3d_active else "WAITING FOR 3D MODEL"
            )
        elif name == "activeModelChanged":
            self._viewer3d_active = str(payload.get("id"))
            if self._viewer3d_active in self._viewer3d_models:
                self.hud.set_projection_status(
                    f"MODEL READY / {self._viewer3d_active}"
                )
        elif name == "commandError":
            self._viewer3d_last_error = str(payload.get("message", ""))[:300]
            if payload.get("command") == "loadModel":
                self.hud.set_projection_status(
                    f"MODEL LOAD FAILED / {self._viewer3d_last_error}"
                )
                self.show_viewer3d(False)
            shot = self._viewer3d_shot
            if shot and payload.get("command") == "screenshot":
                shot["error"] = self._viewer3d_last_error
                shot["event"].set()
        elif name == "screenshot":
            shot = self._viewer3d_shot
            try:
                path = save_screenshot(payload.get("dataUrl"))
            except (ValueError, OSError) as exc:
                if shot:
                    shot["error"] = str(exc)
            else:
                if shot:
                    shot["path"] = str(path)
            if shot:
                shot["event"].set()

    def _viewer3d_set_hud_state(self, snapshot: dict) -> None:
        if self._viewer3d is None:
            return
        self.viewer3d_call(
            "setHudState",
            json.dumps([
                snapshot["state"],
                snapshot["core_color"],
                snapshot["ring_speed"],
                snapshot["glow_intensity"],
                snapshot["particle_count"],
                snapshot["transition_seconds"],
            ]),
        )

    def _active_hud_widget(self) -> QWidget:
        from ui_components.hud_host import use_html_hud

        if (
            getattr(self, "_hud_browser_requested", False)
            or getattr(self, "_hud_browser_loaded", False)
            or use_html_hud()
        ):
            return self._hud_browser_view
        return getattr(self, "_native_hud", None) or self.hud

    def _close_native_whiteboard(self) -> None:
        native = getattr(self, "_native_hud", None)
        if native is not None and hasattr(native, "set_active_page"):
            native.set_active_page("cockpit")
        self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())

    def _open_native_whiteboard(self) -> None:
        native = getattr(self, "_native_hud", None)
        if native is not None and hasattr(native, "set_active_page"):
            native.set_active_page("whiteboard")
            self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
            self._main_content_stack.setCurrentWidget(self._browser_split)
            return
        board = getattr(self, "_native_whiteboard", None)
        if board is not None:
            board.ensure_default_page()
            self._hud_cam_stack.setCurrentWidget(board)

    def _on_native_study_board_command(self, payload: dict) -> None:
        action = str(payload.get("action", "")).strip()
        native = getattr(self, "_native_hud", None)
        if action == "study_board_close":
            if native is not None and hasattr(native, "whiteboard_page"):
                native.whiteboard_page.clear()
            self._native_whiteboard.clear()
            self._close_native_whiteboard()
            return
        if action == "study_board_show":
            title = str(payload.get("title", "Lavagna Studio"))
            map_type = str(payload.get("map_type", "mind_map"))
            label = str(payload.get("label", "MAPPA"))
            svg = str(payload.get("svg", ""))
            loaded = False
            if native is not None and hasattr(native, "whiteboard_page"):
                loaded = native.whiteboard_page.load_svg(
                    title=title,
                    map_type=map_type,
                    label=label,
                    svg_xml=svg,
                )
            if loaded and native is not None:
                native.set_active_page("whiteboard")
                self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
                self._main_content_stack.setCurrentWidget(self._browser_split)
                return
            loaded = self._native_whiteboard.load_svg(
                title=title,
                map_type=map_type,
                label=label,
                svg_xml=svg,
            )
            if loaded:
                self._hud_cam_stack.setCurrentWidget(self._native_whiteboard)
                self._main_content_stack.setCurrentWidget(self._browser_split)

    def _on_native_hud_command(self, payload: dict) -> None:
        action = str(payload.get("action", "")).strip()
        if action in {"study_board_show", "study_board_close"}:
            self._on_native_study_board_command(payload)
            return
        if action == "reveal" and payload.get("on") is not False:
            if getattr(self, "_gev_tab_open", False):
                self.hide_gev_tab()
            else:
                self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
            self._main_content_stack.setCurrentWidget(self._browser_split)
        native = getattr(self, "_native_hud", None)
        if native is not None:
            kw = {k: v for k, v in payload.items() if k != "action"}
            native.handle_command(action, **kw)

    def _send_native_text(self, txt: str) -> None:
        clean = str(txt or "").strip()
        if not clean:
            return
        self._last_native_sent = clean
        self._log.append_log(f"You: {clean}")
        if self.on_text_command:
            threading.Thread(
                target=self.on_text_command, args=(clean,), daemon=True
            ).start()

    def _load_hud_browser(self, url: str) -> None:
        from ui_components.hud_host import load_hud_browser

        load_hud_browser(self, url)

    def _on_hud_browser_load_finished(self, succeeded: bool) -> None:
        from ui_components.hud_host import on_hud_browser_load_finished

        on_hud_browser_load_finished(self, succeeded)

    def _on_hud_render_process_terminated(self, status, exit_code: int) -> None:
        from ui_components.hud_host import on_hud_render_process_terminated

        on_hud_render_process_terminated(self, status, exit_code)

    def _viewer3d_set_hover(self, name: str, text: str) -> None:
        self._viewer3d_hover_state = {"name": name, "text": text}

    def _viewer3d_on_loaded(self, ok: bool) -> None:
        self._viewer3d_loaded = bool(ok)
        pending, self._viewer3d_pending = self._viewer3d_pending, []
        if ok:
            for script in pending:
                self._viewer3d.page().runJavaScript(script)
            self._viewer3d_set_hud_state(self.hud.animation_snapshot())

    def show_viewer3d(self, visible: bool) -> None:
        if visible:
            if not self._viewer3d_models:
                self._log_sig.emit(
                    "Viewer 3D: nessun modello caricato; visualizzazione vuota non aperta."
                )
                return
            view = self._viewer3d_ensure()
            self._hud_cam_stack.setCurrentWidget(view)
            self._main_content_stack.setCurrentWidget(self._browser_split)
        elif self._viewer3d is not None:
            self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())

    def viewer3d_call(self, function: str, args_json: str) -> None:
        from core.viewer3d import build_call
        function, args_json = build_call(function, json.loads(args_json))
        script = (
            f"try {{ window.jarvisViewer.{function}(...JSON.parse({json.dumps(args_json)})); }} "
            f"catch (e) {{ window.jarvisViewer.onEvent('commandError', "
            f"{{command: {json.dumps(function)}, message: String(e && e.message || e)}}); }}"
        )
        self._viewer3d_ensure()
        if function == "clearModel" or (function == "loadModel" and len(json.loads(args_json)) == 1):
            # A replacing load supersedes queued model commands from before page load.
            self._viewer3d_pending = [
                s for s in self._viewer3d_pending
                if not any(f"window.jarvisViewer.{n}(" in s for n in (
                    "loadModel", "clearModel", "removeModel", "setPartInfo",
                    "highlightPart", "explodeModel"))
            ]
        if function in ("flyTo", "addMarker", "setFlights", "loadModel"):
            self.show_viewer3d(True)
        if function in self._LOOK_COMMANDS:
            # Remembered and re-applied after every model load, so a look requested while
            # a model is still loading (or after a failed call) is never lost.
            self._viewer3d_look = {**self._viewer3d_look, function: script}
        if self._viewer3d_loaded:
            self._viewer3d.page().runJavaScript(script)
        else:
            self._viewer3d_pending.append(script)

    def _render_panels(self) -> None:
        active_native = (
            hasattr(self, "_native_hud")
            and self._hud_cam_stack.currentWidget() is self._native_hud
        )
        if (
            self._hud_browser_loaded
            or self._hud_cam_stack.currentWidget() is self._hud_browser_view
            or active_native
        ):
            for widget in (
                self._header_panel,
                self._content_panel,
                self._footer_panel,
                *self._docks.values(),
            ):
                widget.hide()
            if hasattr(self, "_center_split") and hasattr(self._center_split, "setSizes"):
                self._center_split.setSizes([self._center_split.height(), 0])
            return
        widgets = {
            "header": self._header_panel,
            "content": self._content_panel,
            "footer": self._footer_panel,
            **self._docks,
        }
        for name, widget in widgets.items():
            widget.setVisible(self._panel_state.visible(name))

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )

    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        self._main_content_stack.setCurrentWidget(self._browser_split)
        if start:
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )

    def start_camera_stream(self) -> None:
        with self._cam_lock:
            existing = getattr(self, "_cam_thread", None)
            if existing is not None and existing.is_alive():
                return
            self._cam_stop.clear()
            self._cam_stream_sig.emit(True)
            t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
            self._cam_thread = t
            t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text())
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    def load_gev(self, *, select_map: bool = True) -> None:
        """Load the retained Cesium map inside the Chrome-centric GEV workspace."""
        self._main_content_stack.setCurrentWidget(self._browser_split)
        self._hud_cam_stack.setCurrentWidget(self._gev_stack)
        self._gev_stack.setCurrentWidget(self._gev_workspace)
        if select_map:
            self._gev_view_stack.setCurrentWidget(self._gev_view)
        if self._gev_load_started:
            return
        self._gev_retry_count = 0
        retry_timer = getattr(self, "_gev_retry_timer", None)
        if retry_timer is not None:
            retry_timer.stop()
        if not _gev_port_ready():
            max_retries = getattr(self, "_gev_max_retries", 15)
            self._gev_ready_evt.clear()
            self._gev_placeholder_label.setText(
                f"AVVIO GOD'S EYE VIEW… (tentativo 1/{max_retries})"
            )
            if retry_timer is not None:
                retry_timer.start()
            return
        self._gev_load_started = True
        self._gev_ready_evt.clear()
        self._gev_placeholder_label.setText("AVVIO GOD'S EYE VIEW…")
        self._gev_view.load(QUrl(_gev_url()))

    def _retry_gev_load(self) -> None:
        if self._gev_load_started or self._gev_ready_evt.is_set():
            return
        max_retries = getattr(self, "_gev_max_retries", 15)
        self._gev_retry_count = getattr(self, "_gev_retry_count", 0) + 1
        if _gev_port_ready():
            self._gev_load_started = True
            self._gev_ready_evt.clear()
            self._gev_placeholder_label.setText("AVVIO GOD'S EYE VIEW…")
            self._gev_view.load(QUrl(_gev_url()))
            return
        if self._gev_retry_count < max_retries:
            self._gev_placeholder_label.setText(
                f"AVVIO GOD'S EYE VIEW… (tentativo {self._gev_retry_count + 1}/{max_retries})"
            )
            retry_timer = getattr(self, "_gev_retry_timer", None)
            if retry_timer is not None:
                retry_timer.start()
            return
        self._gev_placeholder_label.setText(
            "GEV NON DISPONIBILE — controllare il server"
        )
        self._log_sig.emit(f"GEV: caricamento fallito da {_gev_url()}")

    def show_gev_tab(self) -> None:
        """Show the GEV workspace without changing its selected view."""
        if not self._gev_tab_open:
            self._gev_previous_content_visible = not self._content_panel.isHidden()
            self._gev_previous_split_sizes = self._center_split.sizes()
        self._gev_tab_open = True
        self._content_panel.hide()
        self._main_content_stack.setCurrentWidget(self._browser_split)
        self._hud_cam_stack.setCurrentWidget(self._gev_stack)
        self._gev_stack.setCurrentWidget(self._gev_workspace)
        self._center_split.setSizes([self._center_split.height(), 0])
        self._expand_gev_navigation_panels()

    def show_gev_chrome(self) -> None:
        """Open GEV in the user's normal Chrome profile."""
        self._gev_chrome_toggle.setChecked(True)
        self._gev_view_stack.setCurrentWidget(self._gev_chrome_panel)
        self.show_gev_tab()
        self._apply_gev_content_sizes()
        self._run_gev_chrome_action("start")

    def hide_gev_tab(self) -> None:
        """Return to Jarvis's HUD while keeping the GEV page loaded."""
        if not self._gev_tab_open:
            self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
            return
        self._gev_tab_open = False
        self._hud_cam_stack.setCurrentWidget(self._active_hud_widget())
        if self._gev_previous_content_visible:
            self._content_panel.show()
        else:
            self._content_panel.hide()
        if len(self._gev_previous_split_sizes) == 2:
            self._center_split.setSizes(self._gev_previous_split_sizes)
        self._gev_previous_split_sizes = []

    def _build_gev_chrome_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("GEVChromePanel")
        panel.setStyleSheet(
            f"QWidget#GEVChromePanel {{ background: {C.DARK}; }}"
            f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; padding: 5px 8px; }}"
            f"QPushButton {{ background: {C.PANEL}; color: {C.PRI}; "
            f"border: 1px solid {C.BORDER}; padding: 4px 9px; }}"
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        toolbar = QHBoxLayout()
        self._gev_chrome_address = QLineEdit()
        self._gev_chrome_address.setPlaceholderText("https://…")
        self._gev_chrome_address.returnPressed.connect(
            self._navigate_gev_chrome_address
        )
        toolbar.addWidget(self._gev_chrome_address, stretch=1)
        go_button = QPushButton("GO")
        go_button.clicked.connect(self._navigate_gev_chrome_address)
        toolbar.addWidget(go_button)
        self._gev_chrome_expand_button = QPushButton("ESPANDI")
        self._gev_chrome_expand_button.setToolTip(
            "Espandi l'area GEV; la chat resta montata e si ripristina con RIDUCI"
        )
        self._gev_chrome_expand_button.clicked.connect(
            lambda: self.set_gev_chrome_expanded(not self._gev_chrome_expanded)
        )
        toolbar.addWidget(self._gev_chrome_expand_button)
        layout.addLayout(toolbar)
        self._gev_chrome_status = QLabel(
            "I link si aprono in una scheda di Chrome usando il profilo predefinito. "
            "Controlli e zoom si eseguono nella finestra di Chrome."
        )
        self._gev_chrome_status.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent;"
        )
        layout.addWidget(self._gev_chrome_status)
        layout.addStretch(1)
        return panel

    def _navigate_gev_chrome_address(self) -> None:
        raw_url = self._gev_chrome_address.text().strip()
        if not raw_url:
            return
        url = raw_url if "://" in raw_url else f"https://{raw_url}"
        self._run_gev_chrome_action("navigate", url)

    def _run_gev_chrome_action(self, action: str, value: str = "") -> None:
        self._gev_chrome_status.setText("Chrome sta elaborando il comando…")

        def run() -> None:
            try:
                if action == "start":
                    url = _gev_url()
                elif action == "navigate":
                    url = value
                else:
                    raise ValueError(f"Unsupported GEV Chrome action: {action}")
                open_chrome_url(url)
                self._gev_chrome_result_sig.emit(
                    True,
                    "Pagina aperta in Chrome con il profilo predefinito.",
                    url,
                )
            except Exception as exc:
                self._gev_chrome_result_sig.emit(
                    False,
                    f"Chrome non disponibile: {type(exc).__name__}: {exc}",
                    "",
                )

        threading.Thread(
            target=run,
            daemon=True,
            name="jarvis-gev-chrome-ui",
        ).start()

    def _on_gev_chrome_result(
        self, succeeded: bool, message: str, current_url: str
    ) -> None:
        self._gev_chrome_status.setText(message)
        if succeeded and current_url:
            self._gev_chrome_address.setText(current_url)

    def _submit_gev_jarvis_command(self, command: str) -> None:
        callback = self.on_text_command
        if not callable(callback):
            self._gev_chat_message_sig.emit(
                "system", "JARVIS non è ancora connesso."
            )
            return
        threading.Thread(
            target=callback,
            args=(command,),
            daemon=True,
            name="jarvis-gev-chat-command",
        ).start()

    def _on_gev_chat_message(self, role: str, text: str) -> None:
        self._gev_jarvis_chat.add_message(role, text)

    def _set_gev_panel_visible(
        self, panel: str, visible: bool, splitter: QSplitter
    ) -> None:
        widgets = {
            "chrome": (self._gev_view_stack, self._gev_chrome_toggle),
            "chat": (self._gev_jarvis_chat, self._gev_chat_toggle),
        }
        widget_toggle = widgets.get(panel)
        if widget_toggle is None:
            raise ValueError(f"Unknown GEV panel: {panel}")
        widget, toggle = widget_toggle
        self._gev_panel_visibility[panel] = visible
        widget.setVisible(visible)
        toggle.setChecked(visible)
        QSettings("JarvisVII", "GEV").setValue(f"{panel}_visible", visible)
        width = max(splitter.width(), 640)
        if self._gev_view_stack.isVisible() and self._gev_jarvis_chat.isVisible():
            if self._gev_chrome_expanded:
                splitter.setSizes([width, 0])
            else:
                chat_width = min(360, max(280, width // 4))
                splitter.setSizes([width - chat_width, chat_width])
        elif self._gev_view_stack.isVisible():
            splitter.setSizes([width, 0])
        elif self._gev_jarvis_chat.isVisible():
            splitter.setSizes([0, width])

    def _apply_gev_content_sizes(self) -> None:
        splitter = getattr(self, "_gev_content_splitter", None)
        if splitter is None:
            return
        width = max(splitter.width(), 640)
        if self._gev_view_stack.isVisible() and self._gev_jarvis_chat.isVisible():
            if self._gev_chrome_expanded:
                splitter.setSizes([width, 0])
            else:
                chat_width = min(360, max(280, width // 4))
                splitter.setSizes([width - chat_width, chat_width])
        elif self._gev_view_stack.isVisible():
            splitter.setSizes([width, 0])
        elif self._gev_jarvis_chat.isVisible():
            splitter.setSizes([0, width])

    def set_gev_chrome_expanded(self, expanded: bool) -> None:
        if expanded:
            self.show_gev_chrome()
        self._gev_chrome_expanded = bool(expanded)
        self._gev_chrome_expand_button.setText(
            "RIDUCI" if self._gev_chrome_expanded else "ESPANDI"
        )
        self._apply_gev_content_sizes()

    def _build_browser_panel(self) -> QWidget:
        from ui_components.hud_host import build_browser_panel

        return build_browser_panel(self, on_show_gemini_chat=self._show_gemini_chat)

    def _show_gemini_chat(self) -> None:
        panel = self._gemini_chat_panel
        if panel is not None and self._main_content_stack.indexOf(panel) >= 0:
            try:
                current = self._main_content_stack.currentWidget()
                if current is not panel:
                    self._gemini_previous_widget = current
                self._main_content_stack.setCurrentWidget(panel)
                return
            except RuntimeError as exc:
                self._gemini_chat_panel = None
                self._log_sig.emit(
                    f"Gemini chat: pannello interno non utilizzabile: {exc}"
                )

        self._log_sig.emit(
            "Gemini chat: pannello interno non disponibile; uso la finestra separata."
        )
        try:
            if self._gemini_chat_window is None:
                win_cls = globals().get("GeminiChatWindow") or __getattr__("GeminiChatWindow")
                self._gemini_chat_window = win_cls(self)
            self._gemini_chat_window.show()
            self._gemini_chat_window.raise_()
            self._gemini_chat_window.activateWindow()
        except Exception as exc:
            self._log_sig.emit(f"Gemini chat: apertura non riuscita: {exc}")

    def _close_gemini_chat(self) -> None:
        panel = self._gemini_chat_panel
        previous = self._gemini_previous_widget
        if panel is not None and self._main_content_stack.currentWidget() is panel:
            if (
                previous is not None
                and self._main_content_stack.indexOf(previous) >= 0
            ):
                self._main_content_stack.setCurrentWidget(previous)
            else:
                self._main_content_stack.setCurrentWidget(self._browser_split)
        self._gemini_previous_widget = None

    def _ask_open_streaming_in_chrome(self, url: str) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Streaming protetto")
        dialog.setText(
            "La riproduzione protetta (DRM) non è supportata nel pannello "
            "interno. Apro in Chrome?"
        )
        dialog.setInformativeText(
            "La pagina di ricerca resterà disponibile nel pannello JARVIS."
        )
        open_button = dialog.addButton(
            "Apri in Chrome", QMessageBox.ButtonRole.AcceptRole
        )
        cancel_button = dialog.addButton(
            "Annulla", QMessageBox.ButtonRole.RejectRole
        )
        dialog.setDefaultButton(cancel_button)
        dialog.setEscapeButton(cancel_button)
        dialog.exec()
        return dialog.clickedButton() is open_button

    def _ask_sf3d_fallback(self) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Generazione SF3D lenta")
        dialog.setText(
            "SF3D sta impiegando troppo. Vuoi annullare e usare TripoSR?"
        )
        fallback_button = dialog.addButton(
            "Annulla e usa TripoSR", QMessageBox.ButtonRole.AcceptRole
        )
        continue_button = dialog.addButton(
            "Continua SF3D", QMessageBox.ButtonRole.RejectRole
        )
        dialog.setDefaultButton(continue_button)
        dialog.setEscapeButton(continue_button)
        dialog.exec()
        return dialog.clickedButton() is fallback_button

    def _handle_generation_fallback(self, response: object) -> None:
        if not isinstance(response, dict):
            return
        try:
            confirmed = self._ask_sf3d_fallback()
            response["use_triposr"] = confirmed
            if confirmed:
                self._set_generation_status("TripoSR")
        except Exception as exc:
            response["error"] = str(exc)
            self._log_sig.emit(f"Generazione 3D: dialog fallback non riuscito: {exc}")
        finally:
            event = response.get("event")
            if isinstance(event, threading.Event):
                event.set()

    def _set_generation_status(self, backend: str) -> None:
        backend = str(backend or "").strip()
        if not backend:
            self._generation_tmr.stop()
            self._generation_backend = ""
            self._generation_status_label.clear()
            self._generation_status_label.hide()
            return
        if not self._generation_backend:
            self._generation_started_at = time.monotonic()
            self._generation_elapsed = 0
        self._generation_backend = backend
        self._generation_status_label.show()
        self._tick_generation_status()
        self._generation_tmr.start(1000)

    def _set_generation_elapsed(self, elapsed: int) -> None:
        self._generation_elapsed = max(self._generation_elapsed, int(elapsed))
        self._tick_generation_status()

    def _tick_generation_status(self) -> None:
        if not self._generation_backend:
            return
        elapsed = max(
            self._generation_elapsed,
            int(time.monotonic() - self._generation_started_at),
        )
        self._generation_status_label.setText(
            f"Generazione in corso... [{self._generation_backend}] - {elapsed}s"
        )

    def _confirm_streaming_play_on_ui_thread(self, url: str, response: object) -> None:
        if not isinstance(response, dict):
            return
        try:
            response["confirmed"] = self._ask_open_streaming_in_chrome(url)
        except Exception as exc:
            response["error"] = str(exc)
            self._log_sig.emit(f"Streaming: dialog di conferma non riuscito: {exc}")
        finally:
            event = response.get("event")
            if isinstance(event, threading.Event):
                event.set()

    def _confirm_dependency_install_on_ui_thread(
        self,
        package: str,
        response: object,
    ) -> None:
        if not isinstance(response, dict):
            return
        try:
            response["confirmed"] = self._confirm_dependency_install_direct(package)
        except Exception as exc:
            response["error"] = str(exc)
            self._log_sig.emit(
                f"Installazione dipendenza: richiesta di conferma non riuscita: {exc}"
            )
        finally:
            event = response.get("event")
            if isinstance(event, threading.Event):
                event.set()

    def _confirm_dependency_install_direct(self, package: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Dipendenza mancante",
            f"Sembra che manchi il pacchetto {package}. "
            "Desideri che lo installi ora?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _navigate_browser_address(self) -> None:
        from ui_components.hud_host import navigate_browser_address

        navigate_browser_address(self)

    def _open_current_browser_externally(self) -> bool:
        from ui_components.hud_host import open_current_browser_externally

        return open_current_browser_externally(self, webbrowser_mod=webbrowser)

    def _open_url_in_webview(self, url: str) -> None:
        from ui_components.hud_host import open_url_in_webview

        open_url_in_webview(self, url)

    def _open_task_browser(
        self,
        task_id: str,
        url: str,
        request: tuple[asyncio.AbstractEventLoop, asyncio.Future[str]],
    ) -> None:
        from ui_components.hud_host import open_task_browser

        open_task_browser(self, task_id, url, request)

    def _on_task_browser_load_finished(
        self, view: QWebEngineView, succeeded: bool
    ) -> None:
        from ui_components.hud_host import on_task_browser_load_finished

        on_task_browser_load_finished(self, view, succeeded)

    def _finish_task_browser(
        self,
        task_id: str,
        *,
        text: object = None,
        error: BaseException | None = None,
        cancelled: bool = False,
    ) -> None:
        from ui_components.hud_host import finish_task_browser

        finish_task_browser(self, task_id, text=text, error=error, cancelled=cancelled)

    def _cancel_task_browser(self, task_id: str) -> None:
        from ui_components.hud_host import cancel_task_browser

        cancel_task_browser(self, task_id)

    def _browser_panel_is_active(self) -> bool:
        from ui_components.hud_host import browser_panel_is_active

        return browser_panel_is_active(self)

    def _sync_browser_address(self, url: QUrl) -> None:
        from ui_components.hud_host import sync_browser_address

        sync_browser_address(self, url)

    def _on_browser_load_finished(self, succeeded: bool) -> None:
        from ui_components.hud_host import on_browser_load_finished

        on_browser_load_finished(self, succeeded)

    def _on_browser_navigation_blocked(self) -> None:
        from ui_components.hud_host import on_browser_navigation_blocked

        on_browser_navigation_blocked(self)

    def _press_key_in_webview(self, key: str) -> None:
        from ui_components.hud_host import press_key_in_webview

        press_key_in_webview(self, key)

    def _browser_key_dispatch_finished(self, key: str, dispatched: object) -> None:
        from ui_components.hud_host import browser_key_dispatch_finished

        browser_key_dispatch_finished(self, key, dispatched)

    def _browser_native_key_fallback(self, key: str) -> None:
        from ui_components.hud_host import browser_native_key_fallback

        qtest = globals().get("QTest") or __getattr__("QTest")
        browser_native_key_fallback(self, key, qtest)

    def _click_link_in_webview(self, link_text: str) -> None:
        from ui_components.hud_host import click_link_in_webview

        click_link_in_webview(self, link_text)

    def _browser_link_click_finished(self, result: object) -> None:
        from ui_components.hud_host import browser_link_click_finished

        browser_link_click_finished(self, result)

    def _read_page_aloud(self, mode: str = "page") -> None:
        from ui_components.hud_host import read_page_aloud

        read_page_aloud(self, mode)

    def _on_browser_page_text(self, page_text: object) -> None:
        from ui_components.hud_host import on_browser_page_text

        on_browser_page_text(self, page_text)

    def _page_reader_started(self) -> None:
        self._page_reader_audio_sig.emit(True)

    def _page_reader_finished(self) -> None:
        self._page_reader_audio_sig.emit(False)

    def _stop_page_reading(self) -> None:
        if self._page_read_pending:
            self._page_read_pending = False
            self._page_reader_audio_sig.emit(False)
            self._log_sig.emit("Screen reader: lettura DOM annullata")
            return
        try:
            stopped = self._page_reader.stop()
        except Exception as exc:
            self._log_sig.emit(f"Screen reader: arresto non riuscito: {exc}")
            return
        if stopped:
            self._browser_status.setText("Page reading stop requested")
            self._log_sig.emit("Screen reader: arresto richiesto")
        else:
            self._log_sig.emit("Screen reader: nessuna lettura in corso")

    def _update_browser_navigation(self, _url: QUrl | None = None) -> None:
        self._browser_back_button.setEnabled(self._browser_view.history().canGoBack())
        self._browser_forward_button.setEnabled(
            self._browser_view.history().canGoForward()
        )

    def _browser_go_back(self) -> None:
        self._browser_view.back()
        self._update_browser_navigation()

    def _browser_go_forward(self) -> None:
        self._browser_view.forward()
        self._update_browser_navigation()

    def close_browser(self) -> None:
        self._browser_is_open = False
        self._browser_panel.hide()
        self._browser_split.setSizes([max(self._browser_split.width(), 1), 0])
        previous = self._browser_return_widget
        if previous is not None and self._main_content_stack.indexOf(previous) >= 0:
            self._main_content_stack.setCurrentWidget(previous)
        else:
            self._main_content_stack.setCurrentWidget(self._browser_split)
        self._browser_return_widget = None

    def closeEvent(self, event) -> None:
        self._closing = True
        self._ready_evt.set()
        self.stop_camera_stream()
        cam_thread = getattr(self, "_cam_thread", None)
        if cam_thread is not None and cam_thread.is_alive() and threading.current_thread() is not cam_thread:
            cam_thread.join(timeout=1.0)
        if self._focus_mode:
            self.set_focus_mode(False)
        self._layout_timer.stop()
        self._hud_reload_timer.stop()
        retry_timer = getattr(self, "_gev_retry_timer", None)
        if retry_timer is not None:
            retry_timer.stop()
        self._persist_layout(force=True)
        self._page_read_pending = False
        self._page_reader_audio_sig.emit(False)
        self.hud.stop_animations()
        if getattr(self, "_native_hud", None) is not None:
            self._native_hud.stop_timers()
        if self._title_glow is not None:
            self._title_glow.stop()
        if self._scanline is not None:
            self._scanline.stop()
        try:
            self._page_reader.stop()
        except Exception as exc:
            self._log_sig.emit(f"Screen reader: arresto alla chiusura non riuscito: {exc}")
        try:
            self._browser_automation.close()
        except Exception as exc:
            self._log_sig.emit(
                f"Chrome: arresto alla chiusura non riuscito: {type(exc).__name__}: {exc}"
            )
        super().closeEvent(event)

    def _expand_gev_navigation_panels(self) -> None:
        if not self._gev_tab_open or not self._gev_ready_evt.is_set():
            return
        script = """(() => {
            const panels = [
                ['data-panel', `[data-collapse-target="data-panel"]`],
                ['pp-toggles', `[data-collapse-target="pp-toggles"]`],
                ['global-context-panel', `[data-collapse-target="global-context-panel"]`],
            ];
            const opened = panels.map(([id, toggleSelector]) => {
                const panel = document.getElementById(id);
                if (!panel) return {id, expanded: false};
                if (panel.classList.contains('collapsed')) {
                    panel.querySelector(toggleSelector)?.click();
                }
                return {id, expanded: !panel.classList.contains('collapsed')};
            });
            const controls = ['location-bar', 'control-panel'].map(id => {
                const panel = document.getElementById(id);
                const toggle = panel?.querySelector(`[data-dock-toggle-target="${id}"]`);
                return {
                    id,
                    available: !!panel && !!toggle && !toggle.disabled &&
                        getComputedStyle(panel).display !== 'none',
                };
            });
            return [...opened, ...controls];
        })()"""
        self._gev_page.runJavaScript(script, self._on_gev_panels_expanded)

    def _set_gev_chat_visible(
        self, visible: bool, splitter: QSplitter, toggle: QPushButton
    ) -> None:
        panel = self._gev_jarvis_chat
        panel.setVisible(visible)
        if visible:
            width = max(splitter.width(), 640)
            chat_width = min(360, max(280, width // 3))
            splitter.setSizes([width - chat_width, chat_width])
            panel._input.setFocus()
        else:
            splitter.setSizes([max(splitter.width(), 1), 0])

    def _on_gev_panels_expanded(self, result) -> None:
        expected_open = {"data-panel", "pp-toggles", "global-context-panel"}
        expected_available = {"location-bar", "control-panel"}
        if isinstance(result, list):
            opened = {
                item.get("id")
                for item in result
                if isinstance(item, dict) and item.get("expanded") is True
            }
            available = {
                item.get("id")
                for item in result
                if isinstance(item, dict) and item.get("available") is True
            }
        else:
            opened = set()
            available = set()
        if opened == expected_open and available == expected_available:
            self._log_sig.emit(
                "GEV: Data Layers, Display e Context aperti; Location e Visual Presets disponibili"
            )
        else:
            missing = ", ".join(
                sorted((expected_open - opened) | (expected_available - available))
            )
            self._log_sig.emit(
                f"GEV: controlli richiesti non disponibili ({missing})"
            )

    def _on_gev_load_finished(self, succeeded: bool) -> None:
        if succeeded:
            self._gev_retry_count = 0
            retry_timer = getattr(self, "_gev_retry_timer", None)
            if retry_timer is not None:
                retry_timer.stop()
            self._log_sig.emit("GEV: pagina caricata; attendo il segnale ready")
            return
        self._gev_load_started = False
        self._gev_ready_evt.clear()
        max_retries = getattr(self, "_gev_max_retries", 15)
        if getattr(self, "_gev_retry_count", 0) < max_retries:
            self._gev_placeholder_label.setText(
                f"AVVIO GOD'S EYE VIEW… (tentativo {self._gev_retry_count + 1}/{max_retries})"
            )
            retry_timer = getattr(self, "_gev_retry_timer", None)
            if retry_timer is not None:
                retry_timer.start()
            return
        self._gev_placeholder_label.setText(
            "GEV NON DISPONIBILE — controllare il server"
        )
        self._log_sig.emit(f"GEV: caricamento fallito da {_gev_url()}")

    def _on_gev_message(self, message: dict) -> None:
        message_type = message.get("type")
        if message_type == "gev:ready":
            self._gev_ready_evt.set()
            self._log_sig.emit("GEV: ready")
            self._expand_gev_navigation_panels()
        elif message_type == "gev:view-applied" and message.get("ok") is False:
            self._log_sig.emit(
                f"GEV: vista non applicata: {message.get('error', message.get('steps', []))}"
            )
        elif message_type == "gev:historical-map-applied":
            if message.get("ok") is False:
                self._log_sig.emit(
                    f"GEV: mappa storica non applicata: {message.get('error', 'errore sconosciuto')}"
                )
            else:
                result = message.get("result", {})
                if not isinstance(result, dict):
                    result = {}
                year = result.get("year")
                requested = result.get("requestedYear")
                if year is not None:
                    self._log_sig.emit(
                        f"GEV: snapshot storico {year} caricato"
                        + (f" (richiesto {requested})" if requested != year else "")
                    )
                elif result.get("playing") is not None:
                    self._log_sig.emit(
                        "GEV: riproduzione storica "
                        + ("avviata" if result["playing"] else "fermata")
                    )
                elif result.get("cleared"):
                    self._log_sig.emit("GEV: overlay storico rimosso")
        if callable(self._gev_message_dispatch):
            self._gev_message_dispatch(message)

    def _on_gev_send(self, serialized_message: str) -> None:
        try:
            message = json.loads(serialized_message)
        except json.JSONDecodeError as exc:
            self._log_sig.emit(f"GEV: messaggio in uscita non valido: {exc}")
            return
        if not isinstance(message, dict):
            self._log_sig.emit("GEV: messaggio in uscita non valido (atteso object)")
            return

        action = message.get("action")
        params = message.get("params", {})
        if action == "open":
            self.load_gev()
            return
        if action == "open_tab":
            self.load_gev()
            self.show_gev_tab()
            return
        if action == "hide_tab":
            self.hide_gev_tab()
            return
        if not self._gev_ready_evt.is_set():
            self._log_sig.emit(
                f"GEV: UI non pronta, azione '{action}' non inviata"
            )
            return
        if action in {
            "camera_fly",
            "camera_zoom",
            "camera_tilt",
            "camera_rotate",
            "layer",
            "track",
            "map",
            "annotate",
            "historical_play",
            "historical_stop",
        }:
            self._gev_view_stack.setCurrentWidget(self._gev_view)

        if action == "historical_map":
            historical_message = {
                "type": "gev:historical-map",
                "id": f"jarvis-{time.time_ns()}",
                **params,
            }
            encoded_message = json.dumps(
                historical_message,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
            self._gev_page.runJavaScript(
                f"window.postMessage({encoded_message}, '*');"
            )
            return

        if action.startswith("camera_"):
            camera = self._gev_view_state.get("camera", {})
            if not isinstance(camera, dict):
                camera = {}
            camera = {
                "lat": camera.get("lat", 0),
                "lon": camera.get("lon", 0),
                "altitude_m": camera.get("altitude_m", 800_000),
                "heading_deg": camera.get("heading_deg", 0),
                "pitch_deg": camera.get("pitch_deg", -90),
            }

            if action == "camera_set":
                for key in ("lat", "lon", "altitude_m", "heading_deg", "pitch_deg"):
                    if key in params:
                        camera[key] = params[key]
            elif action == "camera_zoom":
                altitude = camera["altitude_m"]
                level = params.get("level")
                if level == "in":
                    camera["altitude_m"] = max(50, altitude / 2)
                elif level == "out":
                    camera["altitude_m"] = min(20_000_000, altitude * 2)
                elif "altitude_m" in params:
                    camera["altitude_m"] = params["altitude_m"]
                else:
                    self._log_sig.emit("GEV: camera_zoom richiede level o altitude_m")
                    return
            elif action == "camera_tilt":
                if "pitch_deg" not in params:
                    self._log_sig.emit("GEV: camera_tilt richiede pitch_deg")
                    return
                camera["pitch_deg"] = params["pitch_deg"]
            elif action == "camera_rotate":
                if "heading_deg" not in params:
                    self._log_sig.emit("GEV: camera_rotate richiede heading_deg")
                    return
                camera["heading_deg"] = params["heading_deg"]
            elif action == "camera_fly":
                if "lat" not in params or "lon" not in params:
                    self._log_sig.emit("GEV: camera_fly richiede lat e lon")
                    return
                camera["lat"] = params["lat"]
                camera["lon"] = params["lon"]
                if "altitude_m" in params:
                    camera["altitude_m"] = params["altitude_m"]
            elif action == "camera_reset":
                camera = {
                    "lat": 0,
                    "lon": 0,
                    "altitude_m": 800_000,
                    "heading_deg": 0,
                    "pitch_deg": -90,
                }

            camera_ranges = {
                "lat": (-90, 90),
                "lon": (-180, 180),
                "altitude_m": (50, 20_000_000),
                "heading_deg": (0, 360),
                "pitch_deg": (-90, 0),
            }
            for key, (minimum, maximum) in camera_ranges.items():
                value = camera[key]
                if (
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(value)
                    or not minimum <= value <= maximum
                ):
                    self._log_sig.emit(f"GEV: valore camera non valido per {key}")
                    return

            self._gev_view_state["camera"] = camera
            self._gev_view_state["follow"] = None
        elif action == "layer":
            layer_id = _GEV_LAYERS[params["layer"]]
            layers = set(self._gev_view_state["layers"])
            if params["enabled"]:
                layers.add(layer_id)
            else:
                layers.discard(layer_id)
            self._gev_view_state["layers"] = sorted(layers)
        elif action == "track":
            kind = _GEV_FOLLOW_KINDS[params["target_type"]]
            self._gev_view_state["follow"] = {
                "kind": kind,
                "id": params["target_id"],
            }
            self._gev_view_state["layers"] = sorted(
                set(self._gev_view_state["layers"])
                | {"flights" if kind == "aircraft" else "satellites"}
            )
        elif action == "reset":
            self._gev_view_state.update({
                "camera": {
                    "lat": 0,
                    "lon": 0,
                    "altitude_m": 800_000,
                    "heading_deg": 0,
                    "pitch_deg": -90,
                },
                "layers": [],
                "style": None,
                "map": None,
                "follow": None,
                "annotations": [],
            })
        elif action == "annotate":
            annotations = list(self._gev_view_state["annotations"])
            annotations.append({
                "type": "label",
                "latitude": params["lat"],
                "longitude": params["lon"],
                "label": params["text"],
            })
            self._gev_view_state["annotations"] = annotations[-24:]
        else:
            self._log_sig.emit(f"GEV: azione non supportata '{action}'")
            return

        view_message = {
            "type": "gev:view",
            "id": f"jarvis-{time.time_ns()}",
            "view": self._gev_view_state,
        }
        encoded_message = json.dumps(
            view_message, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        self._gev_page.runJavaScript(
            f"window.postMessage({encoded_message}, '*');"
        )

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_jarvis_icon(out_path: Path) -> bool:
        """
        Render a JARVIS arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math

            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )

            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── bright glow soft blur applied before core ─────────────────
            # (draw a slightly larger cyan circle on a separate layer)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))
            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)

            # ── core dot ──────────────────────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch  # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "J.A.R.V.I.S AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError:
            pass

        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "J.A.R.V.I.S AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception:
                pass

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()

        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent / "config" / "jarvis.ico"
        if not ico_path.exists():
            self._build_jarvis_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "J.A.R.V.I.S.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "J.A.R.V.I.S.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "JARVIS"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>JARVIS</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.jarvis.assistant</string>\n'
                    '  <key>CFBundleName</key><string>J.A.R.V.I.S</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "J.A.R.V.I.S.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=J.A.R.V.I.S\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 390
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()

    def _update_metrics(self):
        # SYS MONITOR / ACTIVITY LOG docks removed: only the central HUD still
        # consumes CPU/GPU for its meters. No per-bar/uptime/proc widgets remain.
        snap = _get_metrics().snapshot()
        try:
            self.hud.set_system_metrics(snap["cpu"], snap["gpu"])
        except Exception:
            pass

    def _build_header(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(54)
        w.setStyleSheet(f"background: {C.DARK}; border-bottom: 1px solid {C.BORDER_B};")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 0, 16, 0)

        def _badge(txt, color=C.TEXT_MED):
            l = QLabel(txt)
            l.setFont(QFont("Courier New", 8))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l

        lay.addWidget(_badge("MARK LII", C.PRI_DIM))
        lay.addSpacing(8)
        self._drawer_btn = QPushButton("⚙")
        self._drawer_btn.setFixedSize(26, 26)
        self._drawer_btn.setFont(QFont("Courier New", 11))
        self._drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drawer_btn.setToolTip("Settings & Controls")
        self._drawer_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 4px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI_DIM}; }}
            QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}
        """)
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        lay.addWidget(self._drawer_btn)
        self._connections_btn = QPushButton("INTEGRAZIONI")
        self._connections_btn.setToolTip("Plugins & Connections")
        self._connections_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._connections_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._connections_btn.setStyleSheet(
            f"QPushButton {{ color: {C.PRI}; background: transparent; "
            f"border: 1px solid {C.BORDER}; padding: 5px 8px; }}"
            f"QPushButton:hover {{ border-color: {C.PRI}; }}"
        )
        self._connections_btn.clicked.connect(self._show_connections_dialog)
        lay.addWidget(self._connections_btn)
        lay.addStretch()

        mid = QVBoxLayout(); mid.setSpacing(1)
        _disp = self._assistant_name.upper()
        self._title_lbl = QLabel(_disp)
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_lbl.setFont(QFont("Courier New", 17, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        mid.addWidget(self._title_lbl)
        _sub_text = ("Just A Rather Very Intelligent System"
                     if _disp in ("JARVIS", "J.A.R.V.I.S")
                     else "Personal AI Assistant")
        self._sub_lbl = QLabel("")
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setFont(QFont("Courier New", 7))
        self._sub_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        mid.addWidget(self._sub_lbl)
        
        self._sub_text_full = _sub_text
        self._sub_type_idx = 0
        self._sub_timer = QTimer(self)
        def _type_char():
            if self._sub_type_idx <= len(self._sub_text_full):
                self._sub_lbl.setText(self._sub_text_full[:self._sub_type_idx])
                self._sub_type_idx += 1
            else:
                self._sub_timer.stop()
        self._sub_timer.timeout.connect(_type_char)
        self._sub_timer.start(50)
        
        lay.addLayout(mid)
        lay.addStretch()

        right_col = QVBoxLayout(); right_col.setSpacing(2)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(QFont("Courier New", 14, QFont.Weight.Bold))
        self._clock_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(QFont("Courier New", 7))
        self._date_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._date_lbl)
        lay.addLayout(right_col)
        return w

    def _show_connections_dialog(self) -> None:
        from ui_components.connections_dialog import show_connections_dialog

        show_connections_dialog(self, ui_deps=sys.modules[__name__])

    def _configure_connector_oauth(self, connector: dict) -> bool:
        from ui_components.connections_dialog import configure_connector_oauth

        return configure_connector_oauth(self, connector, ui_deps=sys.modules[__name__])

    def _configure_github_pat(self, connector: dict) -> bool:
        from ui_components.connections_dialog import configure_github_pat

        return configure_github_pat(self, connector, ui_deps=sys.modules[__name__])

    def _prompt_connector_oauth_setup(
        self, connector: dict, parent: QWidget
    ) -> bool:
        message = QMessageBox(parent)
        message.setIcon(QMessageBox.Icon.Information)
        message.setWindowTitle("Configurazione OAuth mancante")
        message.setText(
            f"Per connettere {connector['name']} servono le credenziali OAuth."
        )
        configure = message.addButton(
            "Configura ora", QMessageBox.ButtonRole.AcceptRole
        )
        message.addButton(QMessageBox.StandardButton.Cancel)
        message.exec()
        if message.clickedButton() is not configure:
            return False
        return self._configure_connector_oauth(connector)

    def _apply_theme(self) -> None:
        theme_path = Path(__file__).resolve().parent / "core" / "jarvis_theme.qss"
        theme = theme_path.read_text(encoding="utf-8")
        for name in ("BG", "DARK", "PANEL2", "PRI_DIM", "PRI", "TEXT", "WHITE"):
            theme = theme.replace(f"@{name}@", getattr(C, name))
        self.setStyleSheet(theme)

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))

    def _build_quick_drawer(self) -> QWidget:
        """Floating overlay panel shown when the ⚙ header button is toggled."""
        _BTN_STYLE_PRI = f"""
            QPushButton {{
                background: #00091a; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """
        _BTN_STYLE_DIM = f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}
        """

        w = QWidget(self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.setStyleSheet(f"""
            QWidget#QuickDrawer {{
                background: {C.DARK};
                border: 1px solid {C.BORDER_B};
                border-top: none;
                border-radius: 0 0 6px 6px;
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(5)

        hdr = QLabel("◈ CONTROLS")
        hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent; "
                          f"border-bottom: 1px solid {C.BORDER}; padding-bottom: 4px;")
        lay.addWidget(hdr)

        remote_btn = QPushButton("◉  REMOTE CONTROL")
        remote_btn.setFixedHeight(30)
        remote_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        remote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remote_btn.setStyleSheet(_BTN_STYLE_PRI)
        remote_btn.clicked.connect(self._open_remote)
        lay.addWidget(remote_btn)

        fs_btn = QPushButton("⛶  FULLSCREEN  [F11]")
        fs_btn.setFixedHeight(26)
        fs_btn.setFont(QFont("Courier New", 7))
        fs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fs_btn.setStyleSheet(_BTN_STYLE_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(fs_btn)

        sc_btn = QPushButton("⊞  CREATE DESKTOP SHORTCUT")
        sc_btn.setFixedHeight(26)
        sc_btn.setFont(QFont("Courier New", 7))
        sc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sc_btn.setStyleSheet(_BTN_STYLE_DIM)
        sc_btn.clicked.connect(self._create_desktop_shortcut)
        lay.addWidget(sc_btn)

        self._autostart_btn = QPushButton("◉  AUTO-START: OFF")
        self._autostart_btn.setFixedHeight(26)
        self._autostart_btn.setFont(QFont("Courier New", 7))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.clicked.connect(self._toggle_autostart)
        lay.addWidget(self._autostart_btn)

        cust_btn = QPushButton("⚙  CUSTOMISE ASSISTANT")
        cust_btn.setFixedHeight(26)
        cust_btn.setFont(QFont("Courier New", 7))
        cust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cust_btn.setStyleSheet(_BTN_STYLE_DIM)
        cust_btn.clicked.connect(self._open_customize)
        lay.addWidget(cust_btn)

        # MORNING BRIEF toggle removed with the INPUT dock (no _brief_btn attribute:
        # _update_brief_btn's hasattr guard no-ops).
        lay.addWidget(QWidget())  # spacing placeholder keeps drawer layout stable

        audio_btn = QPushButton("🎧  AUDIO DEVICES")
        audio_btn.setFixedHeight(26)
        audio_btn.setFont(QFont("Courier New", 7))
        audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        audio_btn.setStyleSheet(_BTN_STYLE_DIM)
        audio_btn.clicked.connect(self._open_audio_devices)
        lay.addWidget(audio_btn)

        mem_btn = QPushButton("🧠  MEMORY")
        mem_btn.setFixedHeight(26)
        mem_btn.setFont(QFont("Courier New", 7))
        mem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mem_btn.setStyleSheet(_BTN_STYLE_DIM)
        mem_btn.clicked.connect(self._open_memory_panel)
        lay.addWidget(mem_btn)

        plugin_btn = QPushButton("🧩  PLUGINS")
        plugin_btn.setFixedHeight(26)
        plugin_btn.setFont(QFont("Courier New", 7))
        plugin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plugin_btn.setStyleSheet(_BTN_STYLE_DIM)
        plugin_btn.clicked.connect(self._open_plugin_manager)
        lay.addWidget(plugin_btn)

        self._dictation_btn = QPushButton("🎙  OFFLINE DICTATION")
        self._dictation_btn.setCheckable(True)
        self._dictation_btn.setFixedHeight(30)
        self._dictation_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._dictation_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dictation_btn.setToolTip(
            "Records up to 60 seconds in RAM. Requires faster-whisper and a cached model."
        )
        self._dictation_btn.setStyleSheet(_BTN_STYLE_DIM)
        self._dictation_btn.toggled.connect(self._toggle_dictation)
        lay.addWidget(self._dictation_btn)

        w.adjustSize()
        return w

    def _toggle_dictation(self, enabled: bool) -> None:
        callback = getattr(self, "on_dictation_toggle", None)
        if not callable(callback):
            accepted = False
            self._log_sig.emit("ERR: Offline dictation is not connected")
        else:
            accepted = callback(enabled) is not False
        if not accepted:
            btn = getattr(self, "_dictation_btn", None)
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(not enabled)
                btn.blockSignals(False)
            return
        self._dictation_active = bool(enabled)
        native = getattr(self, "_native_hud", None)
        if native is not None and hasattr(native, "set_dictation_active"):
            native.set_dictation_active(self._dictation_active)
        btn = getattr(self, "_dictation_btn", None)
        if btn is not None:
            btn.setText(
                "■  STOP DICTATION" if enabled else "🎙  OFFLINE DICTATION"
            )

    def _set_dictation_busy(self, busy: bool) -> None:
        btn = getattr(self, "_dictation_btn", None)
        if btn is not None:
            btn.setEnabled(not busy)

    def _system_action(self, action: str) -> None:
        """Dispatch an action from the HUD SISTEMA tab (runs on the Qt thread)."""
        dispatch = {
            "connections": "_show_connections_dialog",
            "fullscreen": "_toggle_fullscreen",
            "desktop_shortcut": "_create_desktop_shortcut",
            "autostart": "_toggle_autostart",
            "remote": "_open_remote",
            "dictation": "_toggle_dictation",
            "mute": "_toggle_mute",
            "interrupt": "_do_interrupt",
            "customize": "_open_customize",
            "audio": "_open_audio_devices",
            "memory": "_open_memory_panel",
            "plugins": "_open_plugin_manager",
            "gev": "show_gev_tab",
            "whiteboard": "_open_native_whiteboard",
        }
        key = str(action).strip().lower()
        method = dispatch.get(key)
        fn = getattr(self, method, None) if method else None
        if callable(fn):
            try:
                if key == "gev":
                    if callable(getattr(self, "load_gev", None)):
                        self.load_gev()
                    fn()
                elif key == "dictation":
                    fn(not getattr(self, "_dictation_active", False))
                else:
                    fn()
            except Exception as exc:
                self._log_sig.emit(f"ERR: system action '{action}' failed: {exc}")
        else:
            self._log_sig.emit(f"ERR: unknown system action '{action}'")

    def _on_dictation_result(self, success: bool, value: str) -> None:
        self._dictation_active = False
        native = getattr(self, "_native_hud", None)
        if native is not None and hasattr(native, "set_dictation_active"):
            native.set_dictation_active(False)
        self._set_dictation_busy(False)
        self._dictation_btn.blockSignals(True)
        self._dictation_btn.setChecked(False)
        self._dictation_btn.setText("🎙  OFFLINE DICTATION")
        self._dictation_btn.blockSignals(False)
        if not success:
            self._log_sig.emit(f"ERR: Offline dictation — {value}")
            return
        existing = self._input.text().strip()
        self._input.setText(f"{existing} {value}".strip())
        self._input.setFocus()
        if native is not None and hasattr(native, "_chat_input"):
            cur = native._chat_input.text().strip()
            native._chat_input.setText(f"{cur} {value}".strip())
            native._chat_input.setFocus()
        self._log_sig.emit(
            "SYS: Dictation ready for review; it has not been sent."
        )

    def _toggle_drawer(self, checked: bool):
        if checked:
            self._position_quick_drawer()
            self._quick_drawer.show()
            self._quick_drawer.raise_()
        else:
            self._quick_drawer.hide()

    def _position_quick_drawer(self):
        if not hasattr(self, '_quick_drawer'):
            return
        _W = 220
        self._quick_drawer.setFixedWidth(_W)
        self._quick_drawer.adjustSize()
        self._quick_drawer.setGeometry(12, 54, _W, self._quick_drawer.sizeHint().height())

    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(5)

        # ── header row ───────────────────────────────────────────────────────
        hdr = QHBoxLayout(); hdr.setSpacing(6)

        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)

        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()

        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(QFont("Courier New", 7))
        self._content_ts_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)

        dismiss = QPushButton("DISMISS  ✕")
        dismiss.setFont(QFont("Courier New", 7))
        dismiss.setFixedHeight(18)
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        dismiss.clicked.connect(w.hide)
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        # ── separator ─────────────────────────────────────────────────────────
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); lay.addWidget(sep)

        # ── text display ──────────────────────────────────────────────────────
        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(QFont("Courier New", 8))
        self._content_display.setMinimumHeight(60)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 3px;
                padding: 6px 8px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 6px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B}; border-radius: 3px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)

        return w

    def _hide_content_if(self, prefix: str) -> None:
        """Close the content panel, but only if it still shows a result whose title starts with prefix."""
        title = self._content_title_lbl.text().upper()
        if self._content_panel.isVisible() and title.startswith(prefix.upper()):
            self._content_panel.hide()

    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        if (
            self._hud_browser_loaded
            or self._hud_cam_stack.currentWidget() is getattr(self, "_native_hud", None)
        ):
            if self._hud_browser_loaded:
                payload_title = json.dumps(title[:48], ensure_ascii=False)
                payload_text = json.dumps(text[:4000], ensure_ascii=False)
                script = (
                    "if (typeof window.jarvisHudMessage === 'function') "
                    f"window.jarvisHudMessage({payload_title}, {payload_text});"
                )
                self._hud_browser_view.page().runJavaScript(script)
            self._content_panel.hide()
            return
        import time as _time
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 220, 120), 220])

    # ── Widget system ────────────────────────────────────────────────────────
    def _build_widget_dock(self) -> QWidget:
        """Creates the floating overlay widget area (bottom-left corner)."""
        dock = QFrame(self)
        dock.setObjectName("widget_dock")
        dock.setStyleSheet("""
            QFrame#widget_dock {
                background: rgba(1,13,20,220);
                border: 1px solid #0d2233;
                border-radius: 8px;
            }
        """)
        dock.setFixedWidth(260)
        dock.setMinimumHeight(40)
        dock.setMaximumHeight(400)
        dock.hide()  # shown only when widgets are added
        self._widget_dock       = dock
        self._widget_dock_lay   = QVBoxLayout(dock)
        self._widget_dock_lay.setContentsMargins(8, 6, 8, 6)
        self._widget_dock_lay.setSpacing(6)
        return dock

    def _build_toast_area(self) -> QWidget:
        """Vertical stack for temporary toast notifications."""
        area = QWidget(self)
        area.setObjectName("toast_area")
        area.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._toast_area     = area
        self._toast_area_lay = QVBoxLayout(area)
        self._toast_area_lay.setContentsMargins(0, 0, 0, 0)
        self._toast_area_lay.setSpacing(4)
        self._toast_area_lay.setAlignment(Qt.AlignmentFlag.AlignBottom)
        area.hide()
        return area

    def _reposition_widget_overlays(self) -> None:
        """Called on resize to keep overlay areas anchored."""
        if hasattr(self, '_widget_dock'):
            margin = 12
            self._widget_dock.move(margin, self.height() - self._widget_dock.height() - margin - 30)
        if hasattr(self, '_toast_area'):
            w = 360
            self._toast_area.setFixedWidth(w)
            self._toast_area.move((self.width() - w) // 2, self.height() - 200)

    def _place_widget(self, widget: QWidget, area: str) -> None:
        if area == "overlay":
            if not hasattr(self, '_widget_dock'):
                self._build_widget_dock()
            self._widget_dock_lay.addWidget(widget)
            self._widget_dock.adjustSize()
            self._widget_dock.show()
            self._reposition_widget_overlays()
        elif area == "toast":
            if not hasattr(self, '_toast_area'):
                self._build_toast_area()
            self._toast_area_lay.addWidget(widget)
            self._toast_area.adjustSize()
            self._toast_area.show()
            self._reposition_widget_overlays()
        else:  # default: "content" panel
            self._content_title_lbl.setText(self._spec_title(widget))
            # Clear previous widget-based content
            while self._content_panel.layout() and self._content_panel.layout().count() > 2:
                item = self._content_panel.layout().takeAt(2)
                if item and item.widget():
                    item.widget().deleteLater()
            # Remove text display, add widget
            self._content_display.hide()
            self._content_panel.layout().addWidget(widget)
            first_show = not self._content_panel.isVisible()
            self._content_panel.show()
            if first_show:
                total = self._center_split.height()
                self._center_split.setSizes([max(total - 280, 120), 280])

    @staticmethod
    def _spec_title(widget: QWidget) -> str:
        lbl = widget.findChild(QLabel)
        return lbl.text() if lbl else "WIDGET"

    def _on_widget(self, spec: dict) -> None:
        """Slot — runs on Qt main thread. Dispatches widget specs to renderers."""
        import time as _t

        from core.widget_registry import registry
        from core.widget_renderers import ToastRenderer  # noqa: F401 — ensure registered

        wid_id   = spec.get("id", "")
        wid_type = spec.get("type", "")
        payload  = spec.get("payload", {})

        # ── Remove ─────────────────────────────────────────────────────────
        if wid_type == "__remove__":
            w = self._active_widgets.pop(wid_id, None)
            if w:
                w.setParent(None)
                w.deleteLater()
            t = self._toast_timers.pop(wid_id, None)
            if t:
                t.stop()
            if hasattr(self, '_widget_dock') and not self._active_widgets:
                self._widget_dock.hide()
            return

        # ── Update in-place ────────────────────────────────────────────────
        if wid_id in self._active_widgets:
            self._active_widgets[wid_id].update_payload(payload)
            return

        # ── Create new ────────────────────────────────────────────────────
        renderer_cls = registry.get_renderer(wid_type)
        if renderer_cls is None:
            print(f"[WidgetSystem] No renderer for type '{wid_type}'")
            return

        area   = spec.get("area", "content")
        widget = renderer_cls(spec)
        self._place_widget(widget, area)
        self._active_widgets[wid_id] = widget

        # ── TTL auto-remove ────────────────────────────────────────────────
        ttl = spec.get("ttl")
        if ttl and isinstance(ttl, (int, float)) and ttl > 0:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda _id=wid_id: self._on_widget({"id": _id, "type": "__remove__", "payload": {}}))
            timer.start(int(ttl * 1000))
            self._toast_timers[wid_id] = timer

    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(22)
        w.setStyleSheet(f"background: {C.DARK}; border-top: 1px solid {C.BORDER};")
        lay = QHBoxLayout(w); lay.setContentsMargins(14, 0, 14, 0)

        def _fl(txt, color=C.TEXT_MED):
            l = QLabel(txt); l.setFont(QFont("Courier New", 7))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l

        lay.addWidget(_fl("[F4] Mute  ·  [F11] Fullscreen"))
        lay.addStretch()
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name}  ·  {size}  ·  Tell {self._assistant_name} what to do with it")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")

    # ── Auto-start ──────────────────────────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, "JARVIS_AI")
                    return True
                except FileNotFoundError:
                    return False
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents"
                        / "com.jarvis.assistant.plist").exists()
            else:
                return (Path.home() / ".config" / "autostart" / "jarvis.desktop").exists()
        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    winreg.DeleteValue(reg, "JARVIS_AI")
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "JARVIS_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.jarvis.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.jarvis.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / "jarvis.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Auto-start {'enabled' if enabled else 'disabled'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Auto-start failed — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        if enabled:
            self._autostart_btn.setText("◉  AUTO-START: ON")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            self._autostart_btn.setText("◉  AUTO-START: OFF")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
            """)

    # Morning briefing removed (JARVIS VII): _toggle_brief/_update_brief_btn deleted.

    # ── Customization ────────────────────────────────────────────────────────────

    def _open_customize(self):
        cfg = _read_full_config()
        from memory.config_manager import (
            get_full_duplex_enabled,
            get_page_reader_engine,
            get_page_reader_speed,
            get_wake_word_enabled,
        )

        if self._customize_overlay:
            self._customize_overlay.hide()
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "IRIS") or "IRIS",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            get_page_reader_engine(),
            get_wake_word_enabled(),
            get_full_duplex_enabled(),
            get_page_reader_speed(),
            parent=cw,
        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        ov.install_wake_word_requested.connect(self._install_wake_word)
        ov.show()
        self._customize_overlay = ov

    def _install_wake_word(self):
        if self._wake_word_setup_active:
            return
        self._wake_word_setup_active = True
        button = getattr(self._customize_overlay, "_wake_word_install_btn", None)
        if button is not None:
            button.setEnabled(False)

        def install():
            from core.wake_word import install_and_download

            success, message = install_and_download(logger=self._log_sig.emit)
            self._wake_word_setup_result_sig.emit(success, message)

        threading.Thread(
            target=install,
            name="wake-word-setup",
            daemon=True,
        ).start()

    def _on_wake_word_setup_result(self, success: bool, message: str):
        self._wake_word_setup_active = False
        button = getattr(self._customize_overlay, "_wake_word_install_btn", None)
        if button is not None:
            button.setEnabled(True)
        prefix = "SYS" if success else "ERR"
        self._log_sig.emit(f"{prefix}: Wake word setup — {message}")

    def _preview_ui_color(self, hex_color: str):
        """Canlı önizleme — tüm arayüzü yeni renge boyar (config'e YAZMAZ)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = "", page_reader_engine: str = "",
                           wake_word_enabled: bool | None = None,
                           full_duplex_enabled: bool | None = None,
                           page_reader_speed: float | None = None):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or "IRIS"
        display = self._assistant_name.upper()
        self.setWindowTitle("JARVIS VII · IRIS")
        self._title_lbl.setText(display)
        if display in ("JARVIS", "J.A.R.V.I.S"):
            self._sub_lbl.setText("Just A Rather Very Intelligent System")
        else:
            self._sub_lbl.setText("Personal AI Assistant")
        self._log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = display

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Tüm arayüzü (paneller, butonlar, kenarlıklar, HUD) canlı boya
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        try:
            data = _read_full_config()
            data["assistant_name"] = self._assistant_name
            data["user_name"] = user_name.strip()
            if ui_color:
                data["ui_color"] = ui_color.strip().lower()
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")

        if page_reader_engine in {"system", "kokoro"}:
            from memory.config_manager import (
                get_page_reader_engine,
                save_page_reader_engine,
            )

            try:
                reader_engine_changed = (
                    page_reader_engine != get_page_reader_engine()
                )
                save_page_reader_engine(page_reader_engine)
                if reader_engine_changed:
                    self._log.append_log(
                        f"SYS: Page reader voice set — {page_reader_engine}"
                    )
            except (OSError, ValueError) as exc:
                self._log.append_log(f"ERR: Page reader setting not saved — {exc}")

        if page_reader_speed is not None:
            from memory.config_manager import (
                get_page_reader_speed,
                save_page_reader_speed,
            )

            try:
                speed = float(page_reader_speed)
                speed_changed = speed != get_page_reader_speed()
                save_page_reader_speed(speed)
                if speed_changed:
                    self._log.append_log(
                        f"SYS: Page reader speed set — {speed:g}x"
                    )
            except (OSError, TypeError, ValueError) as exc:
                self._log.append_log(f"ERR: Page reader speed not saved — {exc}")

        wake_word_changed = False
        full_duplex_changed = False
        if isinstance(wake_word_enabled, bool):
            from memory.config_manager import (
                get_wake_word_enabled,
                save_wake_word_enabled,
            )

            try:
                wake_word_changed = wake_word_enabled != get_wake_word_enabled()
                save_wake_word_enabled(wake_word_enabled)
                if wake_word_changed:
                    self._log.append_log(
                        "SYS: Wake word "
                        + ("enabled" if wake_word_enabled else "disabled")
                    )
            except (OSError, ValueError) as exc:
                self._log.append_log(f"ERR: Wake word setting not saved — {exc}")
                wake_word_changed = False

        if isinstance(full_duplex_enabled, bool):
            from memory.config_manager import (
                get_full_duplex_enabled,
                save_full_duplex_enabled,
            )

            try:
                full_duplex_changed = (
                    full_duplex_enabled != get_full_duplex_enabled()
                )
                save_full_duplex_enabled(full_duplex_enabled)
                if full_duplex_changed:
                    self._log.append_log(
                        "SYS: Experimental voice interruption "
                        + ("enabled" if full_duplex_enabled else "disabled")
                    )
            except (OSError, ValueError) as exc:
                self._log.append_log(
                    f"ERR: Full-duplex setting not saved — {exc}"
                )
                full_duplex_changed = False

        if voice_changed and self.on_voice_change:
            self.on_voice_change()
        if (wake_word_changed or full_duplex_changed) and self.on_audio_input_mode_change:
            self.on_audio_input_mode_change()

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and show it."""
        cw = self.centralWidget()
        ov.adjustSize()
        if isinstance(ov, QWidget) and ov.isWindow() and isinstance(cw, QWidget):
            origin = cw.mapToGlobal(QPoint(0, 0))
            x = origin.x() + max(0, (cw.width() - ov.width()) // 2)
            y = origin.y() + max(0, (cw.height() - ov.height()) // 2)
        else:
            x = max(0, (cw.width() - ov.width()) // 2)
            y = max(0, (cw.height() - ov.height()) // 2)
        ov.setGeometry(x, y, ov.width(), ov.height())
        ov.show()
        ov.raise_()

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._memory_overlay = ov

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, key: str, title: str, detail: str):
        from core.confirm import is_current
        if not is_current(key):
            return
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(lambda accepted: self._on_confirm_answered(key, accepted))
        self._centre_overlay(ov)
        self._confirm_overlay = ov
        self._confirm_overlay_key = key

    def _hide_confirm_banner(self, key: str | None = None):
        if key is not None and key != getattr(self, "_confirm_overlay_key", None):
            return
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None
            self._confirm_overlay_key = None

    def _on_confirm_answered(self, key: str, accepted: bool):
        try:
            from core.confirm import resolve
            resolve(bool(accepted), key=key)
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        ov = PluginManagerOverlay(plugins, parent=self)
        ov.show()
        ov.raise_()
        ov.activateWindow()
        self._plugin_manager_overlay = ov   # keep a reference so it isn't GC'd

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        # Popup "CLIPBOARD DETECTED" disabilitato su richiesta dell'utente.
        return

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - 6
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    # ────────────────────────────────────────────────────────────────────────────

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()

    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")

    def _set_muted_from_signal(self, muted: bool) -> None:
        if bool(muted) != self._muted:
            self._toggle_mute()

    def _style_mute_btn(self):
        # INPUT dock removed: the mute button no longer exists; the HUD shows
        # the microphone state. Keep the method so callers don't break.
        if not hasattr(self, "_mute_btn"):
            return
        if self._muted:
            self._mute_btn.setText("🔇  MICROPHONE MUTED")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #140006; color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C}; border-radius: 3px;
                }}
            """)
        else:
            self._mute_btn.setText("🎙  MICROPHONE ACTIVE")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #00140a; color: {C.GREEN};
                    border: 1px solid {C.GREEN}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #001f10; }}
            """)

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        self._log.append_log(f"You: {txt}")
        if wants_chat(txt):
            self._show_gemini_chat()
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _on_log_message(self, text: str) -> None:
        self._log.append_log(text)
        native = getattr(self, "_native_hud", None)
        raw = str(text or "").strip()
        if native is not None and raw and not raw.startswith("SYS: Native PyQt6"):
            if hasattr(native, "append_system_log"):
                native.append_system_log(raw)
            asst_prefix = f"{str(getattr(self, '_assistant_name', 'IRIS')).casefold()}:"
            lowered = raw.casefold()
            if lowered.startswith(("you:", "tu:", "user:")):
                user_msg = raw.split(":", 1)[1].strip()
                if user_msg and user_msg == getattr(self, "_last_native_sent", None):
                    self._last_native_sent = None
                else:
                    native.append_chat("user", user_msg)
            elif lowered.startswith(("jarvis:", "iris:", "assistant:", asst_prefix)):
                native.append_chat("assistant", raw.split(":", 1)[1].strip())
            elif lowered.startswith(("err:", "term:", "gev:")):
                native.append_chat("system", raw)
        if text.lstrip().startswith("ERR:"):
            self._apply_state("ERROR")

    def _apply_state(self, state: str):
        self.hud.state    = state
        state_map = {
            "SLEEPING": "idle",
            "INITIALISING": "idle",
            "MUTED": "idle",
            "PROCESSING": "thinking",
        }
        visual_state = state_map.get(state.upper(), state.lower())
        if visual_state not in _JARVIS_VISUAL_STATES:
            visual_state = "idle"
        self.hud.set_jarvis_state(visual_state)
        self.hud.speaking = (state.upper() == "SPEAKING")
        if getattr(self, "_native_hud", None) is not None:
            self._native_hud.set_state(state)

    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            from core.api_keys import gemini_api_key
            return bool(gemini_api_key(API_FILE.parent)) and bool(d.get("os_system"))
        except Exception:
            return False

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 390
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def _warn_plaintext_key(self) -> None:
        if os.environ.get("JARVIS_ALLOW_PLAINTEXT_KEY") == "1":
            log_message = (
                "SYS: WARNING - secure storage unavailable: the API key was written "
                "in PLAIN TEXT to config/api_keys.json. Do not share that file."
            )
            dialog_message = (
                "L'archiviazione sicura non è disponibile: la chiave API è stata salvata "
                "IN CHIARO in config/api_keys.json.\n\nNon condividere quel file."
            )
        else:
            log_message = (
                "SYS: secure storage unavailable: the new API key was not saved. "
                "config/api_keys.json may still contain a previously saved key. "
                "Configure secure storage or explicitly allow plaintext fallback."
            )
            dialog_message = (
                "L'archiviazione sicura non è disponibile e la nuova chiave non è stata salvata. "
                "config/api_keys.json potrebbe contenere una chiave salvata in precedenza. "
                "Configura l'archiviazione sicura oppure abilita esplicitamente il fallback "
                "in chiaro impostando JARVIS_ALLOW_PLAINTEXT_KEY=1."
            )
        self._log.append_log(
            log_message
        )
        QMessageBox.warning(
            self, "Chiave API non protetta",
            dialog_message,
        )

    def _on_setup_done(self, key: str, os_name: str):
        from core.api_keys import save_gemini_key
        from core.secret_store import SecretBackendError

        try:
            if not save_gemini_key(CONFIG_DIR, key, os_name):
                self._warn_plaintext_key()
        except SecretBackendError:
            self._warn_plaintext_key()
        self._ready = True
        ready_evt = getattr(self, "_ready_evt", None)
        if ready_evt is not None:
            ready_evt.set()
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "IRIS") or "IRIS"
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")

class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


class JarvisUI:
    def __init__(self, face_path: str, size=None):
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._win = MainWindow(face_path)
        self._win._gev_message_dispatch = self._dispatch_gev_message
        self._win.show()
        self.root = _RootShim(self._app)

    @property
    def focus_mode(self) -> bool:
        return self._win._focus_mode

    def set_focus_mode(self, active: bool) -> None:
        """Thread-safe: callable from tool threads."""
        self._win._focus_mode_sig.emit(bool(active))

    def apply_workspace(self, name: str) -> None:
        self._win._workspace_sig.emit(str(name))

    def set_panel_visible(self, panel: str, visible: bool) -> None:
        self._win._panel_sig.emit(str(panel), bool(visible))

    def float_panel(self, panel: str, floating: bool | None = None) -> None:
        self._win._float_sig.emit(str(panel), -1 if floating is None else int(bool(floating)))

    def restore_layout(self) -> None:
        self._win._restore_layout_sig.emit()

    def system_action(self, action: str) -> None:
        """Thread-safe: run a SISTEMA-tab action on the Qt thread."""
        self._win._system_sig.emit(str(action))

    def viewer3d_show(self, visible: bool) -> None:
        self._win._viewer_show_sig.emit(bool(visible))

    def viewer3d_call(self, function: str, args: list) -> None:
        """Validated here so the tool thread gets the error, not the Qt slot."""
        from core.viewer3d import build_call
        function, args_json = build_call(function, args)
        self._win._viewer_call_sig.emit(function, json.dumps(json.loads(args_json)))

    def viewer3d_hover(self) -> dict:
        """Part currently under the mouse in the 3D viewer ({'name','text'}, empty if none)."""
        return dict(self._win._viewer3d_hover_state)

    def viewer3d_info(self) -> dict:
        """Models loaded in the viewer ({id: {name, parts, nodes, animations}}) and the last page error."""
        return {"models": dict(self._win._viewer3d_models), "active": self._win._viewer3d_active, "last_error": self._win._viewer3d_last_error}

    def viewer3d_screenshot(self, timeout: float = 10.0) -> str:
        """Ask the page for a PNG, wait for Python to save it, return the file path (tool thread)."""
        import threading
        win = self._win
        shot = {"event": threading.Event(), "path": "", "error": ""}
        win._viewer3d_shot = shot
        try:
            self.viewer3d_call("screenshot", [])
            if not shot["event"].wait(timeout):
                raise RuntimeError("the viewer did not answer in time")
        finally:
            win._viewer3d_shot = None
        if shot["error"]:
            raise RuntimeError(shot["error"])
        return shot["path"]

    def panel_status(self) -> dict:
        win = self._win
        return {
            "workspace": win._panel_state.workspace,
            "panels": win._panel_state.snapshot(),
            "floating": dict(win._dock_floating),
        }

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        self._win._muted_sig.emit(bool(v))

    def quit(self) -> None:
        """Thread-safe: request window close on the Qt thread."""
        self._win._quit_sig.emit()

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def browser_automation(self) -> BrowserAutomation:
        return self._win._browser_automation

    def gev_chat_message(self, role: str, text: str) -> None:
        """Forward a JARVIS chat event to the GEV panel on the Qt thread."""
        self._win._gev_chat_message_sig.emit(str(role), str(text))

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_voice_change(self):
        return self._win.on_voice_change

    @on_voice_change.setter
    def on_voice_change(self, cb):
        self._win.on_voice_change = cb

    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change

    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb

    process_voice_keyed_confirmation = True

    def show_confirm(self, key: str, title: str, detail: str) -> None:
        """Thread-safe: raise the irreversible-action gate. Called from action
        handlers running in executor threads, so it goes through a signal."""
        from core.confirm import HUD_DETAIL_LIMIT, HUD_TITLE_LIMIT

        self._win._confirm_sig.emit(
            key, str(title)[:HUD_TITLE_LIMIT], str(detail)[:HUD_DETAIL_LIMIT]
        )

    def hide_confirm(self, key: str) -> None:
        """Thread-safe: take the gate down."""
        self._win._confirm_hide_sig.emit(key)

    @property
    def get_plugins(self):
        return self._win.get_plugins

    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb

    @property
    def get_connectors(self):
        return self._win.get_connectors

    @get_connectors.setter
    def get_connectors(self, cb):
        self._win.get_connectors = cb

    @property
    def begin_connector_oauth(self):
        return self._win.begin_connector_oauth

    @begin_connector_oauth.setter
    def begin_connector_oauth(self, cb):
        self._win.begin_connector_oauth = cb

    @property
    def save_connector_oauth_credentials(self):
        return self._win.save_connector_oauth_credentials

    @save_connector_oauth_credentials.setter
    def save_connector_oauth_credentials(self, cb):
        self._win.save_connector_oauth_credentials = cb

    @property
    def save_connector_token(self):
        return self._win.save_connector_token

    @save_connector_token.setter
    def save_connector_token(self, cb):
        self._win.save_connector_token = cb

    @property
    def grant_connector_scopes(self):
        return self._win.grant_connector_scopes

    @grant_connector_scopes.setter
    def grant_connector_scopes(self, cb):
        self._win.grant_connector_scopes = cb

    @property
    def set_connector_scopes(self):
        return self._win.set_connector_scopes

    @set_connector_scopes.setter
    def set_connector_scopes(self, cb):
        self._win.set_connector_scopes = cb

    @property
    def revoke_connector(self):
        return self._win.revoke_connector

    @revoke_connector.setter
    def revoke_connector(self, cb):
        self._win.revoke_connector = cb

    @property
    def get_public_apis_status(self):
        return self._win.get_public_apis_status

    @get_public_apis_status.setter
    def get_public_apis_status(self, cb):
        self._win.get_public_apis_status = cb

    @property
    def activate_public_apis(self):
        return self._win.activate_public_apis

    @activate_public_apis.setter
    def activate_public_apis(self, cb):
        self._win.activate_public_apis = cb

    @property
    def query_public_apis(self):
        return self._win.query_public_apis

    @query_public_apis.setter
    def query_public_apis(self, cb):
        self._win.query_public_apis = cb

    def set_audio_level(self, level: float) -> None:
        """Thread-safe: feed a 0.0–1.0 live audio level to the HUD waveform.
        Called from the audio threads; a plain float store is atomic under the
        GIL, so no signal/lock is needed for this cosmetic value."""
        try:
            self._win.hud.set_audio_level(level)
            if getattr(self._win, "_native_hud", None) is not None:
                self._win._native_hud.set_audio_level(level)
        except Exception:
            pass

    def notify_phone_connected(self) -> None:
        self._win._phone_connected_sig.emit()

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def set_jarvis_state(self, state: str) -> None:
        """Thread-safe state API for the reactive HUD."""
        normalized = state.strip().lower()
        if normalized not in _JARVIS_VISUAL_STATES:
            expected = ", ".join(sorted(_JARVIS_VISUAL_STATES))
            raise ValueError(f"state must be one of: {expected}")
        self._win._state_sig.emit(normalized.upper())

    def set_generation_status(self, backend: str) -> None:
        """Thread-safe: start, update or clear the live 3D generation HUD status."""
        self._win._generation_status_sig.emit(str(backend or ""))

    def update_generation_progress(self, elapsed: int) -> None:
        """Thread-safe elapsed-time update from the local worker monitor."""
        self._win._generation_elapsed_sig.emit(int(elapsed))

    def request_triposr_fallback(self) -> bool:
        """Ask on the UI thread before cancelling a slow SF3D process."""
        response = {"event": threading.Event(), "use_triposr": False}
        self._win._generation_fallback_sig.emit(response)
        if not response["event"].wait(1800):
            self.write_log("Generazione 3D: conferma fallback scaduta; SF3D continua.")
            return False
        return bool(response["use_triposr"])

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def track_background_task(self, project: str) -> None:
        """Thread-safe: show a live progress widget for a background swarm task in the HUD."""
        self._win._native_hud_cmd_sig.emit({"action": "track_task", "project": str(project)})

    def show_hud_browser(self, url: str) -> None:
        """Load the bridge HUD in Jarvis's central UI without opening a browser."""
        self._win._hud_browser_sig.emit(str(url))

    def handle_native_hud_command(self, action: str, **kwargs) -> bool:
        """Dispatch whiteboard and native HUD commands onto the PyQt6 UI thread."""
        if action in {
            "study_board_show",
            "study_board_close",
            "open_system",
            "pick",
            "tour",
            "run",
            "say",
            "set_task",
            "map_view",
            "reveal",
            "top_view",
            "open_ring",
            "close_ring",
            "zoom",
            "open_panel",
            "toggle_2d_safe",
            "ring_action",
        }:
            self._win._native_hud_cmd_sig.emit({"action": action, **kwargs})
            return True
        return False

    def load_gev(self) -> None:
        self.send_to_gev({"action": "open"})

    def show_gev_tab(self) -> None:
        """Thread-safe: show the Chrome-controlled GEV workspace."""
        self._win._gev_show_sig.emit()

    def show_gev_chrome(self) -> None:
        """Thread-safe: open GEV focused on its visible Chrome panel."""
        self._win._gev_chrome_show_sig.emit()

    def set_gev_chrome_expanded(self, expanded: bool) -> None:
        """Thread-safe: resize the embedded Chrome panel within the GEV workspace."""
        self._win._gev_chrome_expand_sig.emit(bool(expanded))

    def show_gemini_chat(self) -> None:
        """Thread-safe: show the embedded Gemini chat panel."""
        self._win._gemini_chat_sig.emit()

    def confirm_streaming_play_in_chrome(self, url: str, timeout: float = 120) -> bool:
        """Ask on the Qt UI thread before opening protected streaming in Chrome."""
        if QThread.currentThread() == self._win.thread():
            return self._win._ask_open_streaming_in_chrome(url)

        response: dict = {"event": threading.Event()}
        self._win._streaming_play_confirm_sig.emit(url, response)
        if not response["event"].wait(timeout):
            self.write_log(
                "Streaming: conferma DRM scaduta; Chrome non è stato aperto."
            )
            return False
        if "error" in response:
            self.write_log(
                f"Streaming: conferma non disponibile; Chrome non è stato aperto: "
                f"{response['error']}"
            )
            return False
        return response.get("confirmed") is True

    def confirm_dependency_install(self, package: str, timeout: float = 120) -> bool:
        """Ask on the Qt UI thread before installing a project dependency."""
        if QThread.currentThread() == self._win.thread():
            return self._win._confirm_dependency_install_direct(package)

        response: dict = {"event": threading.Event()}
        self._win._dependency_install_confirm_sig.emit(package, response)
        if not response["event"].wait(timeout):
            self.write_log(
                f"Installazione di {package}: conferma scaduta, pacchetto non installato."
            )
            return False
        if "error" in response:
            self.write_log(
                f"Installazione di {package}: conferma non disponibile: "
                f"{response['error']}"
            )
            return False
        return response.get("confirmed") is True

    def open_url_in_webview(self, url: str) -> str:
        normalized_url = normalize_http_url(url)
        self._win._browser_open_sig.emit(normalized_url)
        return normalized_url

    async def open_task_browser_and_read(
        self, task_id: str, url: str
    ) -> str:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        self._win._task_browser_open_sig.emit(task_id, url, (loop, future))
        try:
            return await future
        except asyncio.CancelledError:
            self._win._task_browser_close_sig.emit(task_id)
            raise

    def press_key_in_webview(self, key: str) -> str:
        normalized_key = normalize_web_key(key)
        self._win._browser_key_sig.emit(normalized_key)
        return normalized_key

    def click_link_in_webview(self, link_text: str) -> str:
        normalized_text = normalize_link_text(link_text)
        self._win._browser_click_sig.emit(normalized_text)
        return normalized_text

    def read_page_aloud(self, mode: str = "page") -> None:
        self._win._browser_read_page_sig.emit(mode)

    def stop_reading(self) -> None:
        self._win._browser_stop_reading_sig.emit()

    def close_webview(self) -> None:
        self._win._browser_close_sig.emit()

    def send_to_gev(self, message: dict) -> None:
        if not isinstance(message, dict):
            raise TypeError("GEV message must be a dict")

        action = message.get("action")
        if action not in {
            "open", "open_tab", "hide_tab", "track", "layer", "reset",
            "annotate", "historical_map",
            "camera_set", "camera_fly", "camera_zoom", "camera_tilt",
            "camera_rotate", "camera_reset",
        }:
            raise ValueError(f"Unsupported GEV action: {action}")
        params = message.get("params", {})
        if not isinstance(params, dict):
            raise TypeError("GEV action params must be a dict")
        if action == "historical_map":
            command = params.get("command")
            if command not in {"show", "animate", "stop", "clear"}:
                raise ValueError(f"Unsupported historical map command: {command}")
            if command == "show" and (
                not isinstance(params.get("year"), int)
                or isinstance(params.get("year"), bool)
                or abs(params["year"]) > _GEV_MAX_SAFE_JS_INTEGER
            ):
                raise ValueError("Historical show command requires an integer year")
            if command == "animate":
                for key in ("start_year", "end_year"):
                    if (
                        not isinstance(params.get(key), int)
                        or isinstance(params.get(key), bool)
                        or abs(params[key]) > _GEV_MAX_SAFE_JS_INTEGER
                    ):
                        raise ValueError(f"Historical animate command requires integer {key}")
                speed = params.get("speed", 3)
                if (
                    not isinstance(speed, (int, float))
                    or isinstance(speed, bool)
                    or not 0.5 <= speed <= 30
                    or not math.isfinite(speed)
                    or params["start_year"] > params["end_year"]
                ):
                    raise ValueError("Historical animate command has invalid range or speed")
        if action == "track" and params.get("target_type") not in _GEV_FOLLOW_KINDS:
            raise ValueError(
                f"GEV cannot track target type: {params.get('target_type')}"
            )
        if action == "layer" and params.get("layer") not in _GEV_LAYERS:
            raise ValueError(f"Unsupported GEV layer: {params.get('layer')}")
        if (
            action not in {"open", "open_tab", "hide_tab"}
            and not self._win._gev_ready_evt.is_set()
        ):
            raise RuntimeError("GEV interface is not ready")

        serialized = json.dumps(
            message, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        self._win._gev_send_sig.emit(serialized)

    def wait_for_gev(self, timeout: float = 30.0) -> bool:
        """Wait off the Qt thread until the embedded GEV reports it is ready."""
        return self._win._gev_ready_evt.wait(timeout)

    def on_gev_message(self, callback) -> None:
        self._win._gev_message_callback = callback

    def _dispatch_gev_message(self, message: dict) -> None:
        callback = getattr(self._win, "_gev_message_callback", None)
        if callable(callback):
            callback(message)

    def wait_for_api_key(self):
        ready_evt = getattr(self._win, "_ready_evt", None)
        if ready_evt is not None:
            while not self._win._ready and not getattr(self._win, "_closing", False):
                ready_evt.wait(timeout=0.5)
            return
        while not self._win._ready and not getattr(self._win, "_closing", False):
            time.sleep(0.1)

    def hide_content(self, prefix: str = "IMAGES"):
        """Thread-safe: close the content panel if it is showing a result titled with prefix."""
        self._win._content_hide_sig.emit(prefix)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])

    # ── Widget system API ────────────────────────────────────────────────────
    def show_widget(
        self,
        id: str,
        type: str,
        title: str,
        payload: dict,
        ttl: int = None,
        area: str = "content",
        priority: int = 0,
    ) -> None:
        """
        Thread-safe: show or update a widget in the JARVIS HUD.

        Args:
            id:       Unique identifier (same id = update in-place, not create)
            type:     Widget type: 'text' | 'progress' | 'image' | 'table' |
                      'list' | 'toast' | 'gauge' | 'toggle_list' | 'countdown'
            title:    Short label shown above the widget
            payload:  Type-specific data dict (validated by WidgetRegistry)
            ttl:      Auto-remove after this many seconds (None = permanent)
            area:     'content' | 'overlay' | 'toast'
            priority: Higher = preferred when space is limited
        """
        import core.widget_renderers  # ensure renderers are registered  # noqa: F401
        from core.widget_registry import registry
        spec = {
            "id": id, "type": type, "title": title,
            "payload": payload, "ttl": ttl, "area": area, "priority": priority,
        }
        err = registry.validate(spec)
        if err:
            self.write_log(f"[Widget] Rejected spec for '{id}': {err}")
            return
        self._win._widget_sig.emit(spec)

    def update_widget(self, id: str, payload: dict) -> None:
        """Thread-safe: update an existing widget's payload in-place."""
        from core.widget_registry import registry
        self._win._widget_sig.emit({"id": id, "type": "__update__", "payload": payload})

    def remove_widget(self, id: str) -> None:
        """Thread-safe: remove a widget by id."""
        self._win._widget_sig.emit({"id": id, "type": "__remove__", "payload": {}})

    def prompt_reconfig(self):
        """Thread-safe: show the API key setup overlay (e.g. after an auth error)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: show a webcam frame in the small overlay (screen captures)."""
        self._win._camera_sig.emit(img_bytes)

    def start_camera_stream(self) -> None:
        """Thread-safe: start live camera feed in the full HUD area."""
        self._win.start_camera_stream()

    def stop_camera_stream(self) -> None:
        """Thread-safe: stop the live camera feed."""
        self._win.stop_camera_stream()

    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name

    def start_speaking(self):
        self.set_state("SPEAKING")

    def glance(self, dx: float = 0.0, dy: float = 0.0, hold: float = 1.1) -> None:
        """Thread-safe: cue a brief holographic avatar glance."""
        self._win._glance_sig.emit(float(dx), float(dy), float(hold))

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")


def __getattr__(name: str):
    if name == "QTest":
        from PyQt6.QtTest import QTest as _QTest

        globals()["QTest"] = _QTest
        return _QTest
    if name in {"GeminiChatPanel", "GeminiChatWindow"}:
        from gemini_chat_window import GeminiChatPanel, GeminiChatWindow

        globals()["GeminiChatPanel"] = GeminiChatPanel
        globals()["GeminiChatWindow"] = GeminiChatWindow
        return globals()[name]
    if name == "GevJarvisChat":
        from gev_chat import GevJarvisChat

        globals()["GevJarvisChat"] = GevJarvisChat
        return GevJarvisChat
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")