"""Cockpit flanking HUD widgets: brand badge, live Wi-Fi/LAN radar, log feed, integrity bar, weather, sub-agents, and voice waveform."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import math
import os
import platform
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QConicalGradient, QFont, QPainter, QPen, QTextCursor
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QToolTip,
    QVBoxLayout,
)

from core.guardrails import trusted_internal_subprocess

_CARD_QSS = "QFrame.CockpitCard { background: #000000; border: 0; }"
_HAIRLINE_CARD_QSS = (
    "QFrame.CockpitCard { background: #000000; "
    "border: 1px solid rgba(0, 212, 255, 58); border-radius: 2px; }"
)


def parse_netsh_wlan_output(text: str) -> dict[str, Any]:
    """Extract SSID, signal %, and RX/TX Mbps from ``netsh wlan show interfaces``."""
    ssid = ""
    signal_pct: int | None = None
    rx_mbps: float | None = None
    tx_mbps: float | None = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip().casefold()
        v = val.strip()
        if k == "ssid" and v:
            ssid = v
        elif "signal" in k or "segnale" in k:
            match = re.search(r"(\d{1,3})\s*%", v)
            if match:
                signal_pct = max(0, min(100, int(match.group(1))))
        elif "receive rate" in k or "ricezione" in k:
            match = re.search(r"(\d+(?:[.,]\d+)?)", v)
            if match:
                rx_mbps = float(match.group(1).replace(",", "."))
        elif "transmit rate" in k or "trasmissione" in k:
            match = re.search(r"(\d+(?:[.,]\d+)?)", v)
            if match:
                tx_mbps = float(match.group(1).replace(",", "."))
    return {
        "ssid": ssid,
        "signal_pct": signal_pct,
        "rx_mbps": rx_mbps,
        "tx_mbps": tx_mbps,
    }


def parse_arp_table(text: str) -> list[str]:
    """Return sorted unique private LAN IPv4 hosts from ``arp -a`` output."""
    hosts: set[str] = set()
    for match in re.finditer(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", str(text or "")):
        ip_str = match.group(1)
        try:
            addr = ipaddress.IPv4Address(ip_str)
        except ValueError:
            continue
        if not addr.is_private or addr.is_multicast or addr.is_loopback:
            continue
        last_octet = int(ip_str.rsplit(".", 1)[1])
        if last_octet in (0, 255):
            continue
        hosts.add(ip_str)
    return sorted(hosts)


def compute_system_integrity(
    cpu: float | None,
    ram: float | None,
    has_error: bool = False,
) -> int:
    """Compute a 5-100 system integrity percentage from live telemetry and error state."""
    score = 100.0
    if isinstance(cpu, (int, float)) and math.isfinite(cpu) and cpu > 65.0:
        score -= (float(cpu) - 65.0) * 0.7
    if isinstance(ram, (int, float)) and math.isfinite(ram) and ram > 75.0:
        score -= (float(ram) - 75.0) * 0.9
    if has_error:
        score -= 25.0
    return max(5, min(100, int(round(score))))


def weather_code_to_label(code: int) -> tuple[str, str]:
    """Map an Open-Meteo WMO weather code to ``(icon, Italian description)``."""
    c = int(code)
    if c == 0:
        return "☀", "Sereno"
    if c in (1, 2, 3):
        return "⛅", "Nuvoloso"
    if c in (45, 48):
        return "🌫", "Nebbia"
    if c in (51, 53, 55, 56, 57):
        return "🌦", "Pioggerella"
    if c in (61, 63, 65, 66, 67, 80, 81, 82):
        return "🌧", "Pioggia"
    if c in (71, 73, 75, 77, 85, 86):
        return "❄", "Neve"
    if c in (95, 96, 99):
        return "⛈", "Temporale"
    return "☁", "Variabile"


def _configured_weather_city() -> str:
    env_city = os.environ.get("JARVIS_WEATHER_CITY", "").strip()
    if env_city:
        return env_city
    profile_path = Path(__file__).resolve().parent.parent / "config" / "user_profile.json"
    try:
        if profile_path.exists():
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in ("city", "location", "citta"):
                    val = str(data.get(key) or "").strip()
                    if val:
                        return val
    except Exception:
        pass
    return ""


def _http_json(url: str, timeout: float = 4.0) -> dict[str, Any] | None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "JARVIS-VII-HUD/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return data if isinstance(data, dict) else None


class JarvisBrandHeader(QFrame):
    """Top-left J.A.R.V.I.S holographic title badge."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(8)

        dot = QLabel("●")
        dot.setStyleSheet(
            "color: #00e5ff; font-size: 9px; border: 0; background: transparent;"
        )
        title = QLabel("J.A.R.V.I.S. // ARTIFICIAL INTELLIGENCE")
        title.setStyleSheet(
            "color: #d8f6ff; font-family: 'Consolas', monospace; font-size: 12.5px; "
            "font-weight: bold; letter-spacing: 0.22em; border: 0; background: transparent;"
        )
        lay.addWidget(dot)
        lay.addWidget(title)
        lay.addStretch(1)


class TopTimelineBar(QFrame):
    """Top-center arc status dots + horizontal day timeline strip."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self.setFixedHeight(38)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            painter.fillRect(0, 0, w, h, QColor("#000000"))

            cx = w * 0.5
            # Subtle curved arc of 7 small status dots at top
            dots = 7
            arc_span = min(190.0, max(90.0, w * 0.28))
            for idx in range(dots):
                t = (idx / (dots - 1)) - 0.5
                dx = cx + t * arc_span
                dy = 6.0 + (t * t) * 18.0
                active = idx == 3
                r = 2.8 if active else 1.8
                painter.setPen(
                    QPen(QColor(0, 229, 255, 220 if active else 110), 1.0)
                )
                painter.setBrush(
                    QColor("#00e5ff") if active else QColor(0, 212, 255, 45)
                )
                painter.drawEllipse(QPointF(dx, dy), r, r)

            # Horizontal strip of 19 days centered around today
            today = time.localtime().tm_mday
            count = 19
            start_day = max(1, min(31 - count + 1, today - count // 2))
            strip_w = min(w - 24.0, 420.0)
            cell_w = strip_w / count
            x0 = cx - strip_w * 0.5
            y_box = 18.0
            box_h = 15.0

            painter.setFont(QFont("Consolas", 8))
            for i in range(count):
                day = start_day + i
                rx = x0 + i * cell_w
                rect = QRectF(rx + 1.0, y_box, max(10.0, cell_w - 2.0), box_h)
                if day == today:
                    painter.fillRect(rect, QColor("#00d4ff"))
                    painter.setPen(QColor("#000000"))
                    painter.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                else:
                    painter.setPen(QColor(0, 212, 255, 55))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rect)
                    painter.setPen(QColor("#528aa8"))
                    painter.setFont(QFont("Consolas", 8))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{day:02d}")
        finally:
            painter.end()


class DigitalClockWidget(QFrame):
    """Top-right digital clock and YYYY.MM.DD date indicator."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)

        self._time_lbl = QLabel()
        self._time_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._time_lbl.setStyleSheet(
            "color: #e2f8ff; font-family: 'Consolas', monospace; font-size: 18px; "
            "font-weight: bold; letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        self._date_lbl = QLabel()
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._date_lbl.setStyleSheet(
            "color: #6ea8c2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "letter-spacing: 0.14em; border: 0; background: transparent;"
        )
        lay.addWidget(self._time_lbl)
        lay.addWidget(self._date_lbl)

        self._tick()
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._timer.start()

    def _tick(self) -> None:
        now = time.localtime()
        self._time_lbl.setText(time.strftime("%H:%M:%S", now))
        self._date_lbl.setText(time.strftime("%Y.%m.%d", now))

    def stop_timers(self) -> None:
        self._timer.stop()


class MiniTelemetryRings(QFrame):
    """Row of 4 compact circular cyan gauges (CPU, RAM, NET, CORE)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self.setFixedHeight(52)
        self._metrics: list[tuple[str, int]] = [
            ("CPU", 0),
            ("RAM", 0),
            ("NET", 0),
            ("CORE", 100),
        ]

    def set_values(self, cpu: int, ram: int, net: int, core: int) -> None:
        self._metrics = [
            ("CPU", max(0, min(100, int(cpu)))),
            ("RAM", max(0, min(100, int(ram)))),
            ("NET", max(0, min(100, int(net)))),
            ("CORE", max(0, min(100, int(core)))),
        ]
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            painter.fillRect(0, 0, w, h, QColor("#000000"))

            n = len(self._metrics)
            slot_w = w / max(1, n)
            radius = min(15.0, slot_w * 0.34, h * 0.34)
            cy = h * 0.44

            for idx, (label, val) in enumerate(self._metrics):
                cx = slot_w * (idx + 0.5)
                rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

                track_pen = QPen(QColor(16, 46, 68, 170), 2.5)
                painter.setPen(track_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(rect)

                if val > 0:
                    span = -int(round((val / 100.0) * 360.0 * 16.0))
                    glow = QPen(QColor(0, 229, 255, 70), 4.5)
                    glow.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(glow)
                    painter.drawArc(rect, 90 * 16, span)

                    fg = QPen(QColor("#00e5ff"), 2.4)
                    fg.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(fg)
                    painter.drawArc(rect, 90 * 16, span)

                painter.setPen(QColor("#e2f8ff"))
                painter.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(val))

                lbl_rect = QRectF(cx - slot_w * 0.45, cy + radius + 1.0, slot_w * 0.9, 12.0)
                painter.setPen(QColor("#528aa8"))
                painter.setFont(QFont("Consolas", 6))
                painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, label)
        finally:
            painter.end()


class WifiRadarWidget(QFrame):
    """Animated live Wi-Fi signal + LAN host radar widget."""

    _scan_ready_sig = pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._sweep_deg = 0.0
        self._ssid = "Wi-Fi"
        self._network_name = ""
        self._signal_pct = 0
        self._net_rate_text = "0 B/s"
        self._hosts: list[tuple[float, float, str]] = []
        self._scanning = False
        self._stopped = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(2)

        self._canvas = _RadarPaintSurface(self)
        lay.addWidget(self._canvas, stretch=1)

        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 2, 0)
        self._grid_lbl = QLabel("RADAR // LOCAL GRID")
        self._grid_lbl.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.08em; border: 0; background: transparent;"
        )
        self._info_label = QLabel("CONTACTS: 0")
        self._info_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._info_label.setStyleSheet(
            "color: #6ea8c2; font-family: 'Consolas', monospace; font-size: 8.5px; "
            "letter-spacing: 0.06em; border: 0; background: transparent;"
        )
        foot.addWidget(self._grid_lbl)
        foot.addStretch(1)
        foot.addWidget(self._info_label)
        lay.addLayout(foot)

        self._scan_ready_sig.connect(self._apply_scan_result)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(70)
        self._anim_timer.timeout.connect(self._tick_anim)

        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(12_000)
        self._scan_timer.timeout.connect(self.trigger_scan)

        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._anim_timer.start()
            self._scan_timer.start()
            QTimer.singleShot(400, self.trigger_scan)

    def _tick_anim(self) -> None:
        if not self.isVisible() or self._stopped:
            return
        self._sweep_deg = (self._sweep_deg + 4.5) % 360.0
        self._canvas.update()

    def hideEvent(self, event) -> None:
        self._anim_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            not self._stopped
            and os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen"
            and not self._anim_timer.isActive()
        ):
            self._anim_timer.start()

    def set_net_rate(self, text: str) -> None:
        self._net_rate_text = str(text or "0 B/s")
        self._refresh_caption()

    def network_display_name(self) -> str:
        """Return the active Wi-Fi SSID or Ethernet/Internet network label."""
        return self._network_name or self._ssid or "LAN / Ethernet"

    def _refresh_caption(self) -> None:
        sig_txt = f"{self._signal_pct}%" if self._signal_pct else "--"
        ssid = self._ssid or "LAN"
        n_hosts = len(self._hosts)
        self._info_label.setText(f"CONTACTS: {n_hosts}")
        tip = f"{ssid} · Segnale {sig_txt} · {n_hosts} nodi · Rete {self._net_rate_text}"
        self.setToolTip(tip)
        self._info_label.setToolTip(tip)

    def trigger_scan(self) -> None:
        if self._scanning or self._stopped:
            return
        self._scanning = True
        threading.Thread(target=self._run_scan_bg, daemon=True, name="jarvis-wifi-radar").start()

    def _run_scan_bg(self) -> None:
        wlan_info: dict[str, Any] = {}
        arp_hosts: list[str] = []
        net_name = ""
        is_windows = platform.system() == "Windows"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        run_kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "timeout": 3,
            "creationflags": flags,
        }
        if is_windows:
            run_kwargs["encoding"] = "oem"
            run_kwargs["errors"] = "replace"
        try:
            if is_windows:
                with trusted_internal_subprocess():
                    proc = subprocess.run(
                        ["netsh", "wlan", "show", "interfaces"],
                        **run_kwargs,
                    )
                if getattr(proc, "returncode", 0) in (0, None):
                    wlan_info = parse_netsh_wlan_output(proc.stdout)
        except Exception:
            pass
        if not wlan_info.get("ssid"):
            try:
                import psutil

                stats = psutil.net_if_stats()
                skip_tokens = (
                    "loopback", "vethernet", "virtual", "vmware", "pseudo",
                    "radmin", "vpn", "tap", "tun", "hamachi", "zerotier",
                    "tailscale", "wsl", "hyper-v",
                )
                candidates = [
                    name
                    for name, st in stats.items()
                    if st.isup and not any(tok in name.casefold() for tok in skip_tokens)
                ]
                candidates.sort(
                    key=lambda nm: (
                        0 if any(k in nm.casefold() for k in ("ethernet", "wi-fi", "wlan")) else 1
                    )
                )
                if candidates:
                    net_name = candidates[0]
            except Exception:
                pass
        try:
            with trusted_internal_subprocess():
                proc_arp = subprocess.run(
                    ["arp", "-a"],
                    **run_kwargs,
                )
            arp_hosts = parse_arp_table(proc_arp.stdout)
        except Exception:
            pass
        if not self._stopped:
            self._scan_ready_sig.emit(
                {"wlan": wlan_info, "hosts": arp_hosts, "net_name": net_name}
            )

    def _apply_scan_result(self, payload: dict[str, Any]) -> None:
        self._scanning = False
        wlan = payload.get("wlan") or {}
        raw_hosts = list(payload.get("hosts") or [])
        ssid = str(wlan.get("ssid") or "").strip()
        iface_name = str(payload.get("net_name") or "").strip()
        if ssid:
            self._ssid = ssid
            self._network_name = ssid
            sig = wlan.get("signal_pct")
            self._signal_pct = int(sig) if isinstance(sig, int) else 0
        elif raw_hosts:
            self._ssid = "LAN / Ethernet"
            self._network_name = f"LAN / {iface_name}" if iface_name else "LAN / Ethernet"
            self._signal_pct = 100
        else:
            self._ssid = "Wi-Fi"
            self._network_name = iface_name or "Wi-Fi"
            self._signal_pct = 0
        blips: list[tuple[float, float, str]] = []
        for ip in raw_hosts[:16]:
            digest = hashlib.sha256(str(ip).encode("utf-8")).digest()
            ang = (digest[0] / 255.0) * math.pi * 2.0
            rad = 0.25 + (digest[1] / 255.0) * 0.65
            blips.append((ang, rad, str(ip)))
        self._hosts = blips
        self._refresh_caption()
        self._canvas.update()

    def stop_timers(self) -> None:
        self._stopped = True
        self._anim_timer.stop()
        self._scan_timer.stop()


class _RadarPaintSurface(QFrame):
    """Custom QPainter radar surface owned by WifiRadarWidget."""

    def __init__(self, owner: WifiRadarWidget) -> None:
        super().__init__(owner)
        self._owner = owner
        self._hovered_idx = -1
        self._hit_targets: list[tuple[float, float, str, str]] = []
        self.setMouseTracking(True)
        self.setMinimumSize(160, 145)
        self.setStyleSheet("background: transparent; border: 0;")

    def _compute_targets(self) -> list[tuple[float, float, str, str]]:
        w, h = max(1, self.width()), max(1, self.height())
        cx, cy = w * 0.5, h * 0.5
        r = max(24.0, min(w, h) * 0.44)
        targets: list[tuple[float, float, str, str]] = [
            (cx, cy, "router", self._owner.network_display_name()),
        ]
        for ang, rad_frac, ip in self._owner._hosts:
            bx = cx + math.cos(ang) * r * rad_frac
            by = cy + math.sin(ang) * r * rad_frac
            targets.append((bx, by, "host", str(ip)))
        return targets

    def tooltip_for_point(self, x: float, y: float) -> tuple[int, str]:
        """Return ``(target_index, tooltip_text)`` for a cursor position over a radar dot."""
        targets = self._hit_targets or self._compute_targets()
        best_idx = -1
        best_dist2 = 144.0  # 12 px hit radius
        for idx, (tx, ty, _kind, _val) in enumerate(targets):
            dx = x - tx
            dy = y - ty
            d2 = dx * dx + dy * dy
            if d2 <= best_dist2:
                best_dist2 = d2
                best_idx = idx
        if best_idx < 0:
            return -1, ""
        _tx, _ty, kind, val = targets[best_idx]
        net = self._owner.network_display_name()
        sig = f"{self._owner._signal_pct}%" if self._owner._signal_pct else "--"
        if kind == "router":
            return best_idx, f"Rete: {net}\nSegnale: {sig}\nVelocità: {self._owner._net_rate_text}"
        return best_idx, f"Rete: {net}\nHost: {val}"

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        idx, text = self.tooltip_for_point(pos.x(), pos.y())
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self.update()
        if text:
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self.update()
        QToolTip.hideText()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            cx, cy = w * 0.5, h * 0.5
            r = max(24.0, min(w, h) * 0.44)

            painter.fillRect(0, 0, w, h, QColor("#000000"))

            # Concentric range rings & hairline crosshair
            painter.setPen(QPen(QColor(0, 212, 255, 52), 1.0))
            for frac in (0.33, 0.66, 1.0):
                rr = r * frac
                painter.drawEllipse(QPointF(cx, cy), rr, rr)
            painter.setPen(QPen(QColor(0, 212, 255, 42), 1.0))
            painter.drawLine(int(cx - r), int(cy), int(cx + r), int(cy))
            painter.drawLine(int(cx), int(cy - r), int(cx), int(cy + r))

            # Rotating cyan radar sweep cone
            sweep = QConicalGradient(cx, cy, -self._owner._sweep_deg)
            sweep.setColorAt(0.0, QColor(0, 229, 255, 110))
            sweep.setColorAt(0.14, QColor(0, 229, 255, 24))
            sweep.setColorAt(0.20, QColor(0, 229, 255, 0))
            sweep.setColorAt(1.0, QColor(0, 229, 255, 0))
            painter.setBrush(sweep)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r, r)

            targets = self._compute_targets()
            self._hit_targets = targets

            # Router center node
            if self._hovered_idx == 0:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#e8f8ff"), 1.4))
                painter.drawEllipse(QPointF(cx, cy), 7.5, 7.5)
            painter.setBrush(QColor("#00e5ff"))
            painter.setPen(QPen(QColor("#d8f6ff"), 0.8))
            painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

            # LAN device blips + compact node ID labels for up to 8 blips
            painter.setFont(QFont("Consolas", 7))
            for idx, (bx, by, _kind, ip) in enumerate(targets[1:]):
                target_idx = idx + 1
                if target_idx == self._hovered_idx:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#e8f8ff"), 1.4))
                    painter.drawEllipse(QPointF(bx, by), 7.0, 7.0)
                painter.setBrush(QColor("#00e5ff"))
                painter.setPen(QPen(QColor("#e8f8ff"), 0.9))
                painter.drawEllipse(QPointF(bx, by), 2.4, 2.4)
                if idx < 8:
                    last_octet = str(ip).rsplit(".", 1)[-1]
                    painter.setPen(QColor("#7dc8e8"))
                    painter.drawText(QPointF(bx + 5.0, by + 3.0), f"E-{last_octet}")
        finally:
            painter.end()


class SystemBarsWidget(QFrame):
    """3 compact horizontal telemetry bars (POWER GRID, SHIELD ARRAY, STRUCTURAL INTEGRITY)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self.setFixedHeight(64)
        self._rows: list[tuple[str, int]] = [
            ("POWER GRID", 83),
            ("SHIELD ARRAY", 84),
            ("STRUCTURAL INTEGRITY", 85),
        ]

    def set_values(self, power: int, shield: int, integrity: int) -> None:
        self._rows = [
            ("POWER GRID", max(0, min(100, int(power)))),
            ("SHIELD ARRAY", max(0, min(100, int(shield)))),
            ("STRUCTURAL INTEGRITY", max(0, min(100, int(integrity)))),
        ]
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            painter.fillRect(0, 0, w, h, QColor("#000000"))

            margin_x = 8.0
            bar_w = max(40.0, w - margin_x * 2.0)
            row_h = h / 3.0

            for idx, (label, pct) in enumerate(self._rows):
                top = idx * row_h + 2.0
                lbl_rect = QRectF(margin_x, top, bar_w, 12.0)
                painter.setPen(QColor("#6ea8c2"))
                painter.setFont(QFont("Consolas", 7))
                painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
                painter.setPen(QColor("#d8f6ff"))
                painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{pct}%")

                bar_y = top + 13.0
                painter.fillRect(QRectF(margin_x, bar_y, bar_w, 1.2), QColor("#0d2c42"))
                fill_w = bar_w * (pct / 100.0)
                if fill_w > 0:
                    painter.fillRect(QRectF(margin_x, bar_y - 0.4, fill_w, 2.0), QColor("#00e5ff"))
        finally:
            painter.end()


class LiveLogWidget(QFrame):
    """Bottom-left live system and tool execution log feed."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._count = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)

        hdr = QLabel("SYSTEM RECOGNITION LOG")
        hdr.setStyleSheet(
            "color: #528aa8; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        self._view = QTextBrowser()
        self._view.setOpenExternalLinks(False)
        self._view.setStyleSheet(
            "QTextBrowser { background: #000000; border: 0; color: #7dc8e8; "
            "font-family: 'Consolas', monospace; font-size: 9.5px; } "
            "QScrollBar:vertical { background: transparent; width: 3px; } "
            "QScrollBar::handle:vertical { background: #1d4e78; border-radius: 1px; }"
        )
        self._view.viewport().setStyleSheet("background: #000000;")
        lay.addWidget(self._view, stretch=1)

    def append_entry(self, text: str) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        ts = time.strftime("%H:%M:%S")
        upper = clean.upper()
        if upper.startswith("ERR"):
            color = "#ff3355"
        elif upper.startswith(("WARN", "TERM", "GEV")):
            color = "#f5b041"
        else:
            color = "#7dc8e8"
        if self._count >= 80:
            self._view.clear()
            self._count = 0
        self._count += 1
        escaped = html.escape(clean[:180])
        self._view.append(
            f"<span style='color:#3c6e8a;'>&gt; {ts}</span> "
            f"<span style='color:{color};'>{escaped}</span>"
        )
        self._view.moveCursor(QTextCursor.MoveOperation.End)


class IntegrityChargeBar(QFrame):
    """Top-right circular 360-degree system integrity ring with internal caption."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._value = 100

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(0)

        self._bar_paint = _IntegrityPaintSurface(self)
        lay.addWidget(self._bar_paint)

    def set_value(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))
        self._bar_paint.update()


class _IntegrityPaintSurface(QFrame):
    def __init__(self, owner: IntegrityChargeBar) -> None:
        super().__init__(owner)
        self._owner = owner
        self.setFixedHeight(118)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            val = max(0, min(100, int(self._owner._value)))
            col = (
                QColor("#00e5ff")
                if val >= 80
                else QColor("#f5b041")
                if val >= 55
                else QColor("#ff3355")
            )

            painter.fillRect(0, 0, w, h, QColor("#000000"))

            cx, cy = w * 0.5, h * 0.5
            radius = max(26.0, min(w, h) * 0.5 - 10.0)
            arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

            # Full 360-degree outer track circle
            track_pen = QPen(QColor(16, 48, 72, 150), 6.0)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(track_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(arc_rect)

            # Double-glow active charge arc
            if val > 0:
                span = -int(round((val / 100.0) * 360.0 * 16.0))
                outer_glow = QPen(QColor(col.red(), col.green(), col.blue(), 42), 13.0)
                outer_glow.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(outer_glow)
                painter.drawArc(arc_rect, 90 * 16, span)

                inner_glow = QPen(QColor(col.red(), col.green(), col.blue(), 95), 9.0)
                inner_glow.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(inner_glow)
                painter.drawArc(arc_rect, 90 * 16, span)

                charge_pen = QPen(col, 6.0)
                charge_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(charge_pen)
                painter.drawArc(arc_rect, 90 * 16, span)

            # Thin inner calibration ring
            inner_r = radius - 9.0
            if inner_r > 12.0:
                inner_rect = QRectF(cx - inner_r, cy - inner_r, inner_r * 2.0, inner_r * 2.0)
                painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 90), 1.0))
                painter.drawEllipse(inner_rect)

            # Large centered percentage integer + INTEGRITY caption inside ring
            num_rect = QRectF(cx - radius, cy - 18.0, radius * 2.0, 26.0)
            painter.setPen(QColor("#e8f8ff"))
            painter.setFont(QFont("Consolas", 22, QFont.Weight.Bold))
            painter.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, f"{val}")

            cap_rect = QRectF(cx - radius, cy + 9.0, radius * 2.0, 14.0)
            painter.setPen(QColor("#6ea8c2"))
            painter.setFont(QFont("Consolas", 8))
            painter.drawText(cap_rect, Qt.AlignmentFlag.AlignCenter, "INTEGRITY")
        finally:
            painter.end()


class WeatherHudWidget(QFrame):
    """Compact hairline weather widget with live Open-Meteo current + 4-day forecast."""

    _weather_ready_sig = pyqtSignal(dict)
    _DAY_LABELS = ("Oggi", "Domani", "+2g", "+3g")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_HAIRLINE_CARD_QSS)
        self._stopped = False
        self._fetching = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(3)

        self._hdr = QLabel("WEATHER · LOCAL · --°")
        self._hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(self._hdr)

        self._day_rows: list[tuple[QLabel, QLabel, QLabel]] = []
        for day_name in self._DAY_LABELS:
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            r.setSpacing(6)
            d_lbl = QLabel(day_name)
            d_lbl.setStyleSheet(
                "color: #6ea8c2; font-family: 'Consolas', monospace; font-size: 10px; "
                "border: 0; background: transparent;"
            )
            ic_lbl = QLabel("☁")
            ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic_lbl.setStyleSheet(
                "color: #00e5ff; font-size: 11px; border: 0; background: transparent;"
            )
            t_lbl = QLabel("--° / --°")
            t_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t_lbl.setStyleSheet(
                "color: #d8f6ff; font-family: 'Consolas', monospace; font-size: 10px; "
                "border: 0; background: transparent;"
            )
            r.addWidget(d_lbl, stretch=2)
            r.addWidget(ic_lbl, stretch=1)
            r.addWidget(t_lbl, stretch=2)
            lay.addLayout(r)
            self._day_rows.append((d_lbl, ic_lbl, t_lbl))

        self._weather_ready_sig.connect(self._apply_weather)
        self._timer = QTimer(self)
        self._timer.setInterval(900_000)  # 15 minutes
        self._timer.timeout.connect(self.refresh_weather)

        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._timer.start()
            QTimer.singleShot(600, self.refresh_weather)

    def refresh_weather(self) -> None:
        if self._fetching or self._stopped:
            return
        self._fetching = True
        threading.Thread(target=self._fetch_bg, daemon=True, name="jarvis-weather").start()

    def _fetch_bg(self) -> None:
        city = _configured_weather_city()
        lat: float | None = None
        lon: float | None = None
        try:
            if city:
                geo = _http_json(
                    "https://geocoding-api.open-meteo.com/v1/search"
                    f"?name={urllib.request.quote(city)}&count=1&language=it",
                    timeout=4.0,
                )
                results = (geo or {}).get("results") or []
                if results:
                    lat = float(results[0]["latitude"])
                    lon = float(results[0]["longitude"])
                    city = str(results[0].get("name") or city)
            if lat is None or lon is None:
                loc = _http_json("https://ipwho.is/", timeout=4.0)
                if loc and loc.get("success", True) and "latitude" in loc:
                    lat = float(loc["latitude"])
                    lon = float(loc["longitude"])
                    city = str(loc.get("city") or city or "Locale")
            if lat is not None and lon is not None:
                meteo = _http_json(
                    f"https://api.open-meteo.com/v1/forecast?latitude={lat:.4f}"
                    f"&longitude={lon:.4f}&current_weather=true"
                    "&daily=weathercode,temperature_2m_max,temperature_2m_min&timezone=auto",
                    timeout=4.0,
                )
                cw = (meteo or {}).get("current_weather") or {}
                if "temperature" in cw:
                    icon, desc = weather_code_to_label(int(cw.get("weathercode", 0)))
                    daily = (meteo or {}).get("daily") or {}
                    codes = daily.get("weathercode") or []
                    tmaxs = daily.get("temperature_2m_max") or []
                    tmins = daily.get("temperature_2m_min") or []
                    forecast = []
                    for i in range(min(4, len(codes), len(tmaxs), len(tmins))):
                        d_icon, _ = weather_code_to_label(int(codes[i]))
                        forecast.append((d_icon, float(tmaxs[i]), float(tmins[i])))
                    if not self._stopped:
                        self._weather_ready_sig.emit({
                            "ok": True,
                            "city": city or "LOCAL",
                            "temp": float(cw["temperature"]),
                            "icon": icon,
                            "desc": desc,
                            "forecast": forecast,
                        })
                    return
        except Exception:
            pass
        if not self._stopped:
            self._weather_ready_sig.emit({"ok": False, "city": city or "LOCAL"})

    def _apply_weather(self, data: dict[str, Any]) -> None:
        self._fetching = False
        city = str(data.get("city") or "LOCAL").upper()
        if not data.get("ok"):
            self._hdr.setText(f"WEATHER · {city[:12]} · OFFLINE")
            for _d_lbl, ic_lbl, t_lbl in self._day_rows:
                ic_lbl.setText("☁")
                t_lbl.setText("--° / --°")
            return
        self._hdr.setText(f"WEATHER · {city[:12]} · {round(data['temp'])}°")
        forecast = data.get("forecast") or []
        for idx, (_d_lbl, ic_lbl, t_lbl) in enumerate(self._day_rows):
            if idx < len(forecast):
                ic, hi, lo = forecast[idx]
                ic_lbl.setText(str(ic))
                t_lbl.setText(f"{round(hi)}° / {round(lo)}°")
            else:
                ic_lbl.setText(str(data.get("icon", "☁")))
                t_lbl.setText(f"{round(data['temp'])}° / --°")

    def stop_timers(self) -> None:
        self._stopped = True
        self._timer.stop()


class SubAgentsWidget(QFrame):
    """Compact live Agent Roster with JARVIS highlighted + active sub-agents."""

    DEFAULT_AGENTS = ("Writer", "Browser", "Vision", "GEV", "Watchdog", "Symbiosis")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_HAIRLINE_CARD_QSS)
        self._rows: dict[str, tuple[QLabel, QLabel]] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(2)

        hdr = QLabel("AGENT ROSTER")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        # Static highlighted primary JARVIS row
        j_row = QHBoxLayout()
        j_row.setContentsMargins(0, 1, 0, 1)
        j_dot = QLabel("◉")
        j_dot.setStyleSheet("color: #00e5ff; font-size: 10px; border: 0; background: transparent;")
        j_lbl = QLabel("J.A.R.V.I.S.")
        j_lbl.setStyleSheet(
            "color: #e8f8ff; font-family: 'Consolas', monospace; font-size: 10.5px; "
            "font-weight: bold; border: 0; background: transparent;"
        )
        j_row.addWidget(j_dot)
        j_row.addWidget(j_lbl, stretch=1)
        lay.addLayout(j_row)

        for name in self.DEFAULT_AGENTS:
            r = QHBoxLayout()
            r.setContentsMargins(0, 1, 0, 1)
            dot = QLabel("•")
            dot.setStyleSheet("color: #00d4ff; font-size: 10px; border: 0; background: transparent;")
            lbl = QLabel(name)
            lbl.setStyleSheet(
                "color: #7dc8e8; font-family: 'Consolas', monospace; font-size: 10.5px; "
                "border: 0; background: transparent;"
            )
            st_lbl = QLabel("PRONTO")
            st_lbl.setStyleSheet(
                "color: #528aa8; font-family: 'Consolas', monospace; font-size: 9px; "
                "font-weight: bold; border: 0; background: transparent;"
            )
            r.addWidget(dot)
            r.addWidget(lbl, stretch=1)
            r.addWidget(st_lbl)
            lay.addLayout(r)
            self._rows[name.casefold()] = (dot, st_lbl)

    def set_agent_status(self, name: str, status: str) -> None:
        key = str(name or "").strip().casefold()
        pair = self._rows.get(key)
        if pair is None:
            return
        dot, st_lbl = pair
        clean = str(status or "PRONTO").upper()
        if "ERR" in clean or "FAIL" in clean:
            color = "#ff3355"
        elif "ATTIV" in clean or "RUN" in clean or "SPEAK" in clean:
            color = "#34d399"
        elif "THINK" in clean or "WORK" in clean:
            color = "#f5b041"
        else:
            color = "#00d4ff"
        dot.setStyleSheet(f"color: {color}; font-size: 10px; border: 0; background: transparent;")
        st_lbl.setStyleSheet(
            f"color: {color}; font-family: 'Consolas', monospace; font-size: 9px; "
            "font-weight: bold; border: 0; background: transparent;"
        )
        st_lbl.setText(clean[:10])


class VoiceWavePanel(QFrame):
    """Bottom-right glowing cyan ECG-style voice waveform without header/box."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._level = 0.12
        self._phase = 0.0
        self._speaking = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(0)

        self._surface = _WavePaintSurface(self)
        lay.addWidget(self._surface, stretch=1)

    def set_level(self, level: float) -> None:
        self._level = max(0.08, min(1.0, float(level)))
        self._phase += 0.38
        self._surface.update()

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)
        self._surface.update()


class _WavePaintSurface(QFrame):
    def __init__(self, owner: VoiceWavePanel) -> None:
        super().__init__(owner)
        self._owner = owner
        self.setFixedHeight(56)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            mid = h * 0.5
            painter.fillRect(0, 0, w, h, QColor("#000000"))

            # Faint horizontal baseline
            painter.setPen(QPen(QColor(0, 212, 255, 45), 1.0))
            painter.drawLine(0, int(mid), w, int(mid))

            amp = max(0.14, self._owner._level) * (1.30 if self._owner._speaking else 0.85)
            phase = self._owner._phase
            pts: list[QPointF] = []
            max_y = max(6.0, mid - 6.0)
            for x in range(0, w + 1, 3):
                env = math.sin((x / max(1, w)) * math.pi)
                raw = (
                    math.sin(x * 0.085 + phase) * 0.65
                    + math.sin(x * 0.21 - phase * 1.4) * 0.35
                )
                y = mid + raw * max_y * min(1.0, amp) * env
                pts.append(QPointF(float(x), y))

            if len(pts) >= 2:
                glow_pen = QPen(QColor(0, 229, 255, 75), 4.0)
                glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(glow_pen)
                for i in range(1, len(pts)):
                    painter.drawLine(pts[i - 1], pts[i])

                main_pen = QPen(QColor("#00e5ff"), 1.6)
                main_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(main_pen)
                for i in range(1, len(pts)):
                    painter.drawLine(pts[i - 1], pts[i])
        finally:
            painter.end()
