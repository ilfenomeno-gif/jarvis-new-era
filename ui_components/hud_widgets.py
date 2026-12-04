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
    QVBoxLayout,
)

_CARD_QSS = "QFrame.CockpitCard { background: transparent; border: 0; }"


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
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)

        title = QLabel("J.A.R.V.I.S")
        title.setStyleSheet(
            "color: #00d4ff; font-family: 'Consolas', monospace; font-size: 18px; "
            "font-weight: bold; letter-spacing: 0.22em; border: 0; background: transparent;"
        )
        sub = QLabel("MARK VII · CORE ONLINE")
        sub.setStyleSheet(
            "color: #f5b041; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; letter-spacing: 0.14em; border: 0; background: transparent;"
        )
        bar = QFrame()
        bar.setFixedHeight(2)
        bar.setStyleSheet(
            "background: qlineargradient(x1:0,y1:0,x2:1,y2:0, "
            "stop:0 #00d4ff, stop:0.6 #f5b041, stop:1 transparent); border: 0;"
        )
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addWidget(bar)


class WifiRadarWidget(QFrame):
    """Animated live Wi-Fi signal + LAN host radar widget."""

    _scan_ready_sig = pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._sweep_deg = 0.0
        self._ssid = "Wi-Fi"
        self._signal_pct = 0
        self._net_rate_text = "0 B/s"
        self._hosts: list[tuple[float, float, str]] = []
        self._scanning = False
        self._stopped = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        hdr = QLabel("RADAR WI-FI CASA")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        self._canvas = _RadarPaintSurface(self)
        lay.addWidget(self._canvas, stretch=1)

        self._info_label = QLabel("Scansione LAN in corso…")
        self._info_label.setStyleSheet(
            "color: #c8ebff; font-family: 'Consolas', monospace; font-size: 10px; "
            "border: 0; background: transparent;"
        )
        lay.addWidget(self._info_label)

        self._scan_ready_sig.connect(self._apply_scan_result)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(45)
        self._anim_timer.timeout.connect(self._tick_anim)

        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(12_000)
        self._scan_timer.timeout.connect(self.trigger_scan)

        if os.environ.get("QT_QPA_PLATFORM", "").strip().casefold() != "offscreen":
            self._anim_timer.start()
            self._scan_timer.start()
            QTimer.singleShot(400, self.trigger_scan)

    def _tick_anim(self) -> None:
        self._sweep_deg = (self._sweep_deg + 4.5) % 360.0
        self._canvas.update()

    def set_net_rate(self, text: str) -> None:
        self._net_rate_text = str(text or "0 B/s")
        self._refresh_caption()

    def _refresh_caption(self) -> None:
        sig_txt = f"{self._signal_pct}%" if self._signal_pct else "--"
        ssid = self._ssid or "LAN"
        self._info_label.setText(
            f"{ssid[:14]} · {sig_txt} · {len(self._hosts)} nodi\nRete: {self._net_rate_text}"
        )

    def trigger_scan(self) -> None:
        if self._scanning or self._stopped:
            return
        self._scanning = True
        threading.Thread(target=self._run_scan_bg, daemon=True, name="jarvis-wifi-radar").start()

    def _run_scan_bg(self) -> None:
        wlan_info: dict[str, Any] = {}
        arp_hosts: list[str] = []
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            if platform.system() == "Windows":
                proc = subprocess.run(
                    ["netsh", "wlan", "show", "interfaces"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    creationflags=flags,
                )
                wlan_info = parse_netsh_wlan_output(proc.stdout)
        except Exception:
            pass
        try:
            proc_arp = subprocess.run(
                ["arp", "-a"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=flags,
            )
            arp_hosts = parse_arp_table(proc_arp.stdout)
        except Exception:
            pass
        if not self._stopped:
            self._scan_ready_sig.emit({"wlan": wlan_info, "hosts": arp_hosts})

    def _apply_scan_result(self, payload: dict[str, Any]) -> None:
        self._scanning = False
        wlan = payload.get("wlan") or {}
        if wlan.get("ssid"):
            self._ssid = str(wlan["ssid"])
        if isinstance(wlan.get("signal_pct"), int):
            self._signal_pct = int(wlan["signal_pct"])
        blips: list[tuple[float, float, str]] = []
        for ip in (payload.get("hosts") or [])[:16]:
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
        self.setMinimumSize(160, 145)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            cx, cy = w * 0.5, h * 0.5
            r = max(24.0, min(w, h) * 0.44)

            painter.fillRect(0, 0, w, h, QColor("#000000"))

            # Concentric range rings & crosshair
            painter.setPen(QPen(QColor(0, 212, 255, 65), 1.0))
            for frac in (0.33, 0.66, 1.0):
                rr = r * frac
                painter.drawEllipse(QPointF(cx, cy), rr, rr)
            painter.setPen(QPen(QColor(58, 134, 183, 60), 1.0))
            painter.drawLine(int(cx - r), int(cy), int(cx + r), int(cy))
            painter.drawLine(int(cx), int(cy - r), int(cx), int(cy + r))

            # Rotating radar sweep cone
            sweep = QConicalGradient(cx, cy, -self._owner._sweep_deg)
            sweep.setColorAt(0.0, QColor(0, 212, 255, 115))
            sweep.setColorAt(0.14, QColor(0, 212, 255, 28))
            sweep.setColorAt(0.20, QColor(0, 212, 255, 0))
            sweep.setColorAt(1.0, QColor(0, 212, 255, 0))
            painter.setBrush(sweep)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r, r)

            # Router center node
            painter.setBrush(QColor("#f5b041"))
            painter.drawEllipse(QPointF(cx, cy), 3.5, 3.5)

            # LAN device blips
            for ang, rad_frac, _ip in self._owner._hosts:
                bx = cx + math.cos(ang) * r * rad_frac
                by = cy + math.sin(ang) * r * rad_frac
                painter.setBrush(QColor("#34d399"))
                painter.setPen(QPen(QColor("#a7f3d0"), 0.8))
                painter.drawEllipse(QPointF(bx, by), 3.0, 3.0)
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
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        hdr = QLabel("LOG SISTEMA LIVE")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        self._view = QTextBrowser()
        self._view.setOpenExternalLinks(False)
        self._view.setStyleSheet(
            "QTextBrowser { background: #000000; border: 0; color: #9ed4f5; "
            "font-family: 'Consolas', monospace; font-size: 10px; } "
            "QScrollBar:vertical { background: transparent; width: 5px; } "
            "QScrollBar::handle:vertical { background: #1d4e78; border-radius: 2px; }"
        )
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
            color = "#79c4f2"
        if self._count >= 80:
            self._view.clear()
            self._count = 0
        self._count += 1
        escaped = html.escape(clean[:180])
        self._view.append(
            f"<span style='color:#4d7a99;'>{ts}</span> "
            f"<span style='color:{color};'>{escaped}</span>"
        )
        self._view.moveCursor(QTextCursor.MoveOperation.End)


class IntegrityChargeBar(QFrame):
    """Top-right segmented Arc-Reactor charge bar with centered integrity %."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._value = 100

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        hdr = QLabel("INTEGRITÀ SISTEMA")
        hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        self._bar_paint = _IntegrityPaintSurface(self)
        lay.addWidget(self._bar_paint)

    def set_value(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))
        self._bar_paint.update()


class _IntegrityPaintSurface(QFrame):
    def __init__(self, owner: IntegrityChargeBar) -> None:
        super().__init__(owner)
        self._owner = owner
        self.setFixedHeight(116)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            val = max(0, min(100, int(self._owner._value)))
            col = (
                QColor("#00d4ff")
                if val >= 80
                else QColor("#f5b041")
                if val >= 55
                else QColor("#ff3355")
            )

            painter.fillRect(0, 0, w, h, QColor("#000000"))

            cx, cy = w * 0.5, h * 0.5
            radius = max(24.0, min(w, h) * 0.5 - 10.0)
            arc_rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)

            # Full 360-degree outer track circle
            track_pen = QPen(QColor(22, 54, 82, 140), 7.0)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(track_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(arc_rect)

            # Subtle ambient glow behind active charge arc
            if val > 0:
                span = -int(round((val / 100.0) * 360.0 * 16.0))
                glow_col = QColor(col.red(), col.green(), col.blue(), 60)
                glow_pen = QPen(glow_col, 11.0)
                glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(glow_pen)
                painter.drawArc(arc_rect, 90 * 16, span)

                charge_pen = QPen(col, 7.0)
                charge_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(charge_pen)
                painter.drawArc(arc_rect, 90 * 16, span)

            # Thin inner calibration ring
            inner_r = radius - 9.0
            if inner_r > 12.0:
                inner_rect = QRectF(cx - inner_r, cy - inner_r, inner_r * 2.0, inner_r * 2.0)
                painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 95), 1.0))
                painter.drawEllipse(inner_rect)

            # Centered percentage label
            painter.setPen(QColor("#e8f8ff"))
            painter.setFont(QFont("Consolas", 16, QFont.Weight.Bold))
            painter.drawText(arc_rect, Qt.AlignmentFlag.AlignCenter, f"{val}%")
        finally:
            painter.end()


class WeatherHudWidget(QFrame):
    """User location + live Open-Meteo weather card below the integrity bar."""

    _weather_ready_sig = pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._stopped = False
        self._fetching = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)

        hdr = QLabel("METEO POSIZIONE")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        row = QHBoxLayout()
        self._temp_lbl = QLabel("⛅ --°C")
        self._temp_lbl.setStyleSheet(
            "color: #f5b041; font-family: 'Consolas', monospace; font-size: 16px; "
            "font-weight: bold; border: 0; background: transparent;"
        )
        self._detail_lbl = QLabel("Rilevamento…")
        self._detail_lbl.setWordWrap(True)
        self._detail_lbl.setStyleSheet(
            "color: #c8ebff; font-family: 'Segoe UI', sans-serif; font-size: 11px; "
            "border: 0; background: transparent;"
        )
        row.addWidget(self._temp_lbl)
        row.addWidget(self._detail_lbl, stretch=1)
        lay.addLayout(row)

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
                    f"&longitude={lon:.4f}&current_weather=true",
                    timeout=4.0,
                )
                cw = (meteo or {}).get("current_weather") or {}
                if "temperature" in cw:
                    icon, desc = weather_code_to_label(int(cw.get("weathercode", 0)))
                    if not self._stopped:
                        self._weather_ready_sig.emit({
                            "ok": True,
                            "city": city or "Locale",
                            "temp": float(cw["temperature"]),
                            "wind": float(cw.get("windspeed", 0.0)),
                            "icon": icon,
                            "desc": desc,
                        })
                    return
        except Exception:
            pass
        if not self._stopped:
            self._weather_ready_sig.emit({"ok": False, "city": city or "Locale"})

    def _apply_weather(self, data: dict[str, Any]) -> None:
        self._fetching = False
        if not data.get("ok"):
            self._temp_lbl.setText("☁ --°C")
            self._detail_lbl.setText(f"{data.get('city', 'Locale')} · Meteo offline")
            return
        self._temp_lbl.setText(f"{data['icon']} {round(data['temp'])}°C")
        self._detail_lbl.setText(
            f"{data['city']} · {data['desc']}\nVento {round(data['wind'])} km/h"
        )

    def stop_timers(self) -> None:
        self._stopped = True
        self._timer.stop()


class SubAgentsWidget(QFrame):
    """Compact live list of JARVIS's core sub-agents and their states."""

    DEFAULT_AGENTS = ("Writer", "Browser", "Vision", "GEV", "Watchdog", "Symbiosis")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._rows: dict[str, tuple[QLabel, QLabel]] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)

        hdr = QLabel("SOTTO-AGENTI JARVIS")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

        for name in self.DEFAULT_AGENTS:
            r = QHBoxLayout()
            r.setContentsMargins(0, 1, 0, 1)
            dot = QLabel("●")
            dot.setStyleSheet("color: #3a86b7; font-size: 9px; border: 0; background: transparent;")
            lbl = QLabel(name)
            lbl.setStyleSheet(
                "color: #c8ebff; font-family: 'Consolas', monospace; font-size: 11px; "
                "border: 0; background: transparent;"
            )
            st_lbl = QLabel("PRONTO")
            st_lbl.setStyleSheet(
                "color: #6a96b5; font-family: 'Consolas', monospace; font-size: 9.5px; "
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
            color = "#3a86b7"
        dot.setStyleSheet(f"color: {color}; font-size: 9px; border: 0; background: transparent;")
        st_lbl.setStyleSheet(
            f"color: {color}; font-family: 'Consolas', monospace; font-size: 9.5px; "
            "font-weight: bold; border: 0; background: transparent;"
        )
        st_lbl.setText(clean[:10])


class VoiceWavePanel(QFrame):
    """Bottom-right multi-trace animated voice waveform for JARVIS speech."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("class", "CockpitCard")
        self.setStyleSheet(_CARD_QSS)
        self._level = 0.12
        self._phase = 0.0
        self._speaking = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        hdr = QLabel("ONDE VOCE JARVIS")
        hdr.setStyleSheet(
            "color: #79c4f2; font-family: 'Consolas', monospace; font-size: 10px; "
            "font-weight: bold; letter-spacing: 0.10em; border: 0; background: transparent;"
        )
        lay.addWidget(hdr)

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
        self.setMinimumHeight(74)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            mid = h * 0.5
            painter.fillRect(0, 0, w, h, QColor("#000000"))

            # Center axis
            painter.setPen(QPen(QColor(29, 78, 120, 90), 1.0))
            painter.drawLine(0, int(mid), w, int(mid))

            amp = max(0.12, self._owner._level) * (1.25 if self._owner._speaking else 0.85)
            phase = self._owner._phase
            traces = (
                ("#00d4ff", 2.0, 1.0, 0.055),
                ("#7af3ff", 1.3, 0.65, 0.085),
                ("#f5b041", 1.1, 0.45, 0.035),
            )
            for col_hex, width_px, scale, freq in traces:
                painter.setPen(QPen(QColor(col_hex), width_px))
                prev = QPointF(0.0, mid)
                for x in range(4, w + 1, 4):
                    env = math.sin((x / max(1, w)) * math.pi)
                    y = mid + math.sin(x * freq + phase) * (mid - 8) * min(1.0, amp) * scale * env
                    curr = QPointF(float(x), y)
                    painter.drawLine(prev, curr)
                    prev = curr
        finally:
            painter.end()
