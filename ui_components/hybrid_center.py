"""Self-contained HTML5 Iron-Man / JARVIS 3-ring robotic HUD with horizontal callouts."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView

HYBRID_MSG_PREFIX = "HYBRID_MSG:"
_LOG = logging.getLogger(__name__)


def parse_hybrid_console_message(message: str) -> dict[str, Any] | None:
    """Parse ``HYBRID_MSG:<json>`` console messages emitted by the HTML5 center stage."""
    if not isinstance(message, str) or not message.startswith(HYBRID_MSG_PREFIX):
        return None
    raw = message[len(HYBRID_MSG_PREFIX) :].strip()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def build_hybrid_center_html(
    modules: list[dict[str, Any]],
    dependencies: dict[str, list[str]],
    data_sections: list[dict[str, Any]] | None = None,
) -> str:
    """Build the pure-black 3-ring robotic HUD with Iron-Man horizontal callouts."""
    safe_modules = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    safe_deps = json.dumps(dependencies, ensure_ascii=False).replace("</", "<\\/")
    safe_sections = json.dumps(data_sections or [], ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JARVIS Robotic HUD</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #000000;
    color: #c8ebff;
    font-family: "Segoe UI", "Consolas", monospace;
    user-select: none;
  }}
  canvas#stage {{
    display: block;
    width: 100%;
    height: 100%;
    background: #000000;
    cursor: default;
    touch-action: none;
  }}
  canvas#stage.panning {{
    cursor: grabbing;
  }}
  #topRightCtl {{
    position: fixed;
    top: 8px;
    right: 10px;
    display: flex;
    align-items: center;
    gap: 5px;
    z-index: 10;
  }}
  .ctl-btn, #stateBadge {{
    padding: 4px 8px;
    border-radius: 4px;
    border: 1px solid rgba(58, 134, 183, 0.55);
    background: rgba(5, 13, 22, 0.88);
    font-size: 10px;
    font-family: "Consolas", monospace;
    letter-spacing: 0.08em;
    color: #00d4ff;
  }}
  .ctl-btn {{
    cursor: pointer;
  }}
  .ctl-btn:hover {{
    border-color: #f5b041;
    color: #ffffff;
    background: rgba(16, 46, 76, 0.94);
  }}
  #hintBadge {{
    position: fixed;
    top: 8px;
    left: 10px;
    padding: 4px 10px;
    border-radius: 4px;
    border: 1px solid rgba(58, 134, 183, 0.35);
    background: rgba(5, 13, 22, 0.85);
    font-size: 10px;
    letter-spacing: 0.04em;
    color: #79b8e0;
    pointer-events: none;
  }}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<div id="hintBadge">HOVER: ANTEPRIMA · CLICK SETTORE: MENU IRON-MAN · CENTRO: CHIUDI · ROTELLA: ZOOM</div>
<div id="topRightCtl">
  <button class="ctl-btn" id="zoomOutBtn" title="Zoom -">−</button>
  <button class="ctl-btn" id="zoomResetBtn" title="Reset Zoom">100%</button>
  <button class="ctl-btn" id="zoomInBtn" title="Zoom +">+</button>
  <div id="stateBadge">STATO · IDLE</div>
</div>
<script>
(() => {{
  const MODULES = {safe_modules};
  const DEPS = {safe_deps};
  const DATA_SECTIONS = {safe_sections};
  const BY_ID = Object.create(null);
  MODULES.forEach((m) => {{ BY_ID[m.id] = m; }});

  // Semantic JARVIS / Iron Man / Vision palette themes
  const STATE_THEMES = {{
    IDLE:      {{ accent: "#00d4ff", glow: "rgba(0, 212, 255, 0.30)",  joint: "#f5b041", steel: "#3a86b7" }},
    SPEAKING:  {{ accent: "#7af3ff", glow: "rgba(122, 243, 255, 0.38)", joint: "#f5b041", steel: "#00b4d8" }},
    LISTENING: {{ accent: "#34d399", glow: "rgba(52, 211, 153, 0.34)",  joint: "#ffd166", steel: "#10b981" }},
    THINKING:  {{ accent: "#f5b041", glow: "rgba(245, 176, 65, 0.34)",  joint: "#ffd166", steel: "#d97706" }},
    ERROR:     {{ accent: "#ff3355", glow: "rgba(255, 51, 85, 0.36)",   joint: "#ff8c2b", steel: "#e11d48" }},
  }};

  const OUTER_SECTORS = [
    {{ id: "dati",    short: "DATI",          preview: "Palette, Moduli, Architettura & JSON" }},
    {{ id: "sistema", short: "SISTEMA",       preview: "Schermo, Audio, Memoria, Auto-Start" }},
    {{ id: "plugins", short: "PLUGINS",       preview: "Integrazioni Cloud & Estensioni" }},
    {{ id: "azioni",  short: "AZIONI RAPIDE", preview: "Remote, Dettatura, GEV, Lavagna" }},
  ];

  const SISTEMA_ITEMS = [
    {{ id: "fullscreen",       label: "FULLSCREEN (F11)",         directAction: "fullscreen",       items: [] }},
    {{ id: "autostart",        label: "AUTO-START: OFF",          directAction: "autostart",        items: [] }},
    {{ id: "desktop_shortcut", label: "CREATE DESKTOP SHORTCUT",  directAction: "desktop_shortcut", items: [] }},
    {{ id: "audio",            label: "AUDIO DEVICES",            directAction: "audio",            items: [] }},
    {{ id: "memory",           label: "MEMORY",                   directAction: "memory",           items: [] }},
    {{ id: "customize",        label: "CUSTOMISE ASSISTANT",      directAction: "customize",        items: [] }},
  ];

  const AZIONI_ITEMS = [
    {{ id: "remote",         label: "REMOTE CONTROL",    directAction: "remote",         items: [] }},
    {{ id: "dictation",      label: "OFFLINE DICTATION", directAction: "dictation",      items: [] }},
    {{ id: "gev",            label: "GOD'S EYE VIEW",    directAction: "gev",            items: [] }},
    {{ id: "whiteboard",     label: "LAVAGNA STUDIO",    directAction: "whiteboard",     items: [] }},
  ];

  const METRIC_ORDER = ["CPU", "MEM", "NET", "GPU", "TMP", "UP", "PROC", "OS"];
  const PALETTE_ITEMS = [
    "Sfondo puro #000000",
    "Blu acciaio metallico #1d4e78 / #3a86b7",
    "Azzurro / Ciano elettrico #00d4ff",
    "Avvisi critici Arancione #ff8c2b / Rosso #ff3355",
    "Oro Iron Man #f5b041",
    "Verde Smeraldo / Visione #34d399",
  ];

  const canvas = document.getElementById("stage");
  const ctx = canvas.getContext("2d", {{ alpha: false }});
  const stateBadge = document.getElementById("stateBadge");
  const zoomOutBtn = document.getElementById("zoomOutBtn");
  const zoomResetBtn = document.getElementById("zoomResetBtn");
  const zoomInBtn = document.getElementById("zoomInBtn");

  const st = {{
    width: 960,
    height: 620,
    dpr: 1,
    t: 0,
    paused: false,
    amp: 0.25,
    sysState: "IDLE",
    selectedId: "core",
    viewId: null,
    openArc: null,        // null | "dati" | "sistema" | "plugins" | "azioni" | "telemetry"
    openSide: "right",    // "left" | "right" side of the clicked sector
    activeSecIdx: null,   // Level 2 section index inside openArc
    activeSubIdx: null,   // Selected Level 2 sub-item
    detailText: "",
    plugins: [],
    zoom: 1.0,
    targetZoom: 1.0,
    autoFit: 1.0,
    shiftX: 0,
    panX: 0,
    panY: 0,
    mx: -9999,
    my: -9999,
    hoverCore: 0,
    hoverTarget: null,
    metrics: {{
      CPU:  {{ pct: 0,   text: "0%" }},
      MEM:  {{ pct: 0,   text: "0%" }},
      NET:  {{ pct: 0,   text: "0 B/s" }},
      GPU:  {{ pct: 0,   text: "N/D" }},
      TMP:  {{ pct: 0,   text: "N/D" }},
      UP:   {{ pct: 0,   text: "0h" }},
      PROC: {{ pct: 0,   text: "0" }},
      OS:   {{ pct: 100, text: "WIN" }},
    }},
    ringHitRegions: [],
    cardHitBoxes: [],
  }};

  function emit(payload) {{
    try {{
      console.log("{HYBRID_MSG_PREFIX}" + JSON.stringify(payload));
    }} catch (_e) {{
      // Ignore closed channel
    }}
  }}

  function resize() {{
    st.dpr = Math.min(window.devicePixelRatio || 1, 2);
    st.width = Math.max(260, window.innerWidth || canvas.clientWidth || 960);
    st.height = Math.max(240, window.innerHeight || canvas.clientHeight || 620);
    canvas.width = Math.floor(st.width * st.dpr);
    canvas.height = Math.floor(st.height * st.dpr);
  }}
  window.addEventListener("resize", resize);
  if (typeof ResizeObserver === "function") {{
    new ResizeObserver(resize).observe(document.body);
  }}
  resize();

  function setZoom(nextZoom) {{
    st.targetZoom = Math.max(0.65, Math.min(2.4, Number(nextZoom) || 1.0));
    zoomResetBtn.textContent = Math.round(st.targetZoom * 100) + "%";
  }}
  function resetView() {{
    st.targetZoom = 1.0;
    st.panX = 0;
    st.panY = 0;
    zoomResetBtn.textContent = "100%";
  }}
  zoomOutBtn.addEventListener("click", () => setZoom(st.targetZoom - 0.18));
  zoomInBtn.addEventListener("click", () => setZoom(st.targetZoom + 0.18));
  zoomResetBtn.addEventListener("click", resetView);

  function activeTheme() {{
    const key = String(st.sysState || "IDLE").toUpperCase();
    if (key.includes("ERR")) return STATE_THEMES.ERROR;
    if (key.includes("THINK") || key.includes("PROC")) return STATE_THEMES.THINKING;
    if (key.includes("LISTEN")) return STATE_THEMES.LISTENING;
    if (key.includes("SPEAK")) return STATE_THEMES.SPEAKING;
    return STATE_THEMES.IDLE;
  }}

  function normAngle(a) {{
    const twoPi = Math.PI * 2;
    let res = a % twoPi;
    if (res < 0) res += twoPi;
    return res;
  }}

  function angleInArc(ang, start, end) {{
    const span = end - start;
    if (span >= Math.PI * 2 - 0.001) return true;
    const a = normAngle(ang);
    const s = normAngle(start);
    const e = normAngle(end);
    if (s <= e) return a >= s && a <= e;
    return a >= s || a <= e;
  }}

  function normalizeRingKey(ringId) {{
    const key = String(ringId || "").trim().toLowerCase();
    if (key === "quick") return "azioni";
    return key;
  }}

  function drawNeuralNetwork(w, h) {{
    const cols = 7;
    const rows = 6;
    const nodes = [];
    for (let i = 0; i < cols * rows; i++) {{
      const col = i % cols;
      const row = Math.floor(i / cols);
      const phase = i * 2.399;
      nodes.push({{
        x: ((col + 0.5 + Math.sin(st.t * 0.16 + phase) * 0.11) / cols) * w,
        y: ((row + 0.5 + Math.cos(st.t * 0.13 + phase) * 0.11) / rows) * h,
      }});
    }}

    ctx.lineWidth = 0.8;
    for (let i = 0; i < nodes.length; i++) {{
      const nearby = [];
      for (let j = i + 1; j < nodes.length; j++) {{
        const dx = nodes[j].x - nodes[i].x;
        const dy = nodes[j].y - nodes[i].y;
        const distance = Math.hypot(dx, dy);
        if (distance < Math.min(150, w * 0.22)) nearby.push({{ j, dx, dy, distance }});
      }}
      nearby.sort((a, b) => a.distance - b.distance);
      nearby.slice(0, 3).forEach((edge) => {{
        const strength = 1 - edge.distance / Math.min(150, w * 0.22);
        ctx.strokeStyle = "rgba(0, 212, 255, " + (0.035 + strength * 0.065).toFixed(3) + ")";
        ctx.beginPath();
        ctx.moveTo(nodes[i].x, nodes[i].y);
        ctx.lineTo(nodes[edge.j].x, nodes[edge.j].y);
        ctx.stroke();

        if ((i + edge.j) % 4 === 0) {{
          const progress = (st.t * 0.22 + i * 0.173 + edge.j * 0.071) % 1;
          const px = nodes[i].x + edge.dx * progress;
          const py = nodes[i].y + edge.dy * progress;
          ctx.fillStyle = "rgba(0, 212, 255, 0.16)";
          ctx.beginPath();
          ctx.arc(px, py, 3.2, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = "rgba(143, 252, 255, 0.75)";
          ctx.beginPath();
          ctx.arc(px, py, 1.1, 0, Math.PI * 2);
          ctx.fill();
        }}
      }});

      if (i % 3 === 0) {{
        ctx.fillStyle = "rgba(0, 212, 255, 0.16)";
        ctx.beginPath();
        ctx.arc(nodes[i].x, nodes[i].y, 1.4, 0, Math.PI * 2);
        ctx.fill();
      }}
    }}
  }}

  function drawSegmentedWedge(rIn, rOut, a0, a1, opts, theme) {{
    const mid = (a0 + a1) * 0.5;
    const isHov = Boolean(opts.hovered);
    const isAct = Boolean(opts.active);

    ctx.save();
    ctx.beginPath();
    ctx.arc(0, 0, rOut, a0, a1);
    ctx.arc(0, 0, rIn, a1, a0, true);
    ctx.closePath();

    const g = ctx.createRadialGradient(0, 0, rIn, 0, 0, rOut);
    if (isAct) {{
      g.addColorStop(0, "rgba(24, 72, 114, 0.94)");
      g.addColorStop(0.55, "rgba(44, 116, 178, 0.95)");
      g.addColorStop(1, "rgba(12, 36, 62, 0.95)");
    }} else if (isHov) {{
      g.addColorStop(0, "rgba(22, 68, 108, 0.92)");
      g.addColorStop(0.55, "rgba(38, 102, 158, 0.92)");
      g.addColorStop(1, "rgba(10, 30, 52, 0.92)");
    }} else {{
      g.addColorStop(0, "rgba(7, 19, 34, 0.92)");
      g.addColorStop(0.55, "rgba(18, 48, 78, 0.90)");
      g.addColorStop(1, "rgba(6, 15, 28, 0.94)");
    }}
    ctx.fillStyle = g;
    ctx.fill();

    // Primary beveled border
    ctx.strokeStyle = isAct ? theme.joint : isHov ? theme.accent : theme.steel;
    ctx.lineWidth = isAct || isHov ? 2.1 : 1.3;
    ctx.stroke();

    // Double robotic inner highlight arc
    ctx.strokeStyle = isAct
      ? theme.joint
      : isHov
      ? "rgba(180, 240, 255, 0.72)"
      : "rgba(96, 176, 228, 0.34)";
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.arc(0, 0, rOut - 3, a0 + 0.02, a1 - 0.02);
    ctx.stroke();

    // Corner precision mechanical brackets (gold/steel joints)
    if (opts.joints) {{
      const notch = Math.min(7, (rOut - rIn) * 0.25);
      ctx.strokeStyle = isAct || isHov ? theme.joint : "rgba(245, 176, 65, 0.55)";
      ctx.lineWidth = 1.5;
      [a0 + 0.015, a1 - 0.015].forEach((edge) => {{
        ctx.beginPath();
        ctx.moveTo(Math.cos(edge) * (rIn + 2), Math.sin(edge) * (rIn + 2));
        ctx.lineTo(Math.cos(edge) * (rIn + notch), Math.sin(edge) * (rIn + notch));
        ctx.stroke();
      }});
    }}

    ctx.restore();
    return mid;
  }}

  function drawArcLabel(r, mid, text, color, fontSpec, maxWidth) {{
    ctx.save();
    ctx.translate(Math.cos(mid) * r, Math.sin(mid) * r);
    let rot = mid + Math.PI * 0.5;
    const deg = normAngle(mid);
    if (deg > 0.12 && deg < Math.PI - 0.12) {{
      rot -= Math.PI;
    }}
    ctx.rotate(rot);
    ctx.fillStyle = color;
    ctx.font = fontSpec;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (maxWidth > 0) {{
      ctx.fillText(text, 0, 0, maxWidth);
    }} else {{
      ctx.fillText(text, 0, 0);
    }}
    ctx.restore();
  }}

  function buildArcSections(arcId) {{
    const key = normalizeRingKey(arcId);
    if (key === "dati") {{
      const list = [
        {{ id: "sec_palette", label: "PALETTE HUD", items: PALETTE_ITEMS }},
        {{ id: "sec_modules", label: "MODULI (" + MODULES.length + ")", isModules: true, items: MODULES.map((m) => "#" + m.rk + " " + m.nm) }},
      ];
      DATA_SECTIONS.forEach((sec, idx) => {{
        list.push({{
          id: "sec_data_" + idx,
          label: String(sec.t || ("SEZIONE " + (idx + 1))).replace(/^\\d+\\.\\s*/, ""),
          items: Array.isArray(sec.items) ? sec.items : [],
        }});
      }});
      list.push({{ id: "export_json", label: "ESPORTA JSON", directAction: "export_json", items: [] }});
      return list;
    }}
    if (key === "sistema") {{
      return SISTEMA_ITEMS;
    }}
    if (key === "azioni") {{
      return AZIONI_ITEMS;
    }}
    if (key === "plugins") {{
      const list = [
        {{ id: "connections", label: "INTEGRAZIONI (GOOGLE, GITHUB…)", directAction: "connections", items: [] }},
        {{ id: "plugins", label: "GESTIONE PLUGINS", directAction: "plugins", items: [] }},
      ];
      st.plugins.forEach((p, idx) => {{
        const label = typeof p === "string" ? p : String((p && p.name) || ("PLUGIN " + (idx + 1)));
        const ok = typeof p === "object" && p !== null ? p.enabled !== false : true;
        list.push({{
          id: "plug_" + idx,
          label: (ok ? "✓ " : "✗ ") + label,
          items: [ok ? "Stato: attivo" : "Stato: disattivato", "Gestisci nella scheda Plugins"],
        }});
      }});
      if (st.plugins.length === 0) {{
        list.push({{
          id: "plug_empty",
          label: "STATO PLUGINS (0 SYNC)",
          items: ["Nessun plugin sincronizzato", "Apri Integrazioni o Gestione Plugins"],
        }});
      }}
      return list;
    }}
    if (key === "telemetry") {{
      return METRIC_ORDER.map((k) => ({{
        id: "tel_" + k,
        label: k + " · " + (st.metrics[k] ? st.metrics[k].text : "N/D"),
        pct: st.metrics[k] ? st.metrics[k].pct : 0,
        items: [
          "Metrica: " + k,
          "Valore live: " + (st.metrics[k] ? st.metrics[k].text : "N/D"),
          "Carico: " + Math.round((st.metrics[k] ? st.metrics[k].pct : 0)) + "%",
        ],
      }}));
    }}
    return [];
  }}

  function drawIronManCallouts(anchorScreenX, anchorScreenY, side, theme) {{
    const sections = buildArcSections(st.openArc);
    if (!sections.length) return;

    const w = st.width;
    const h = st.height;
    const isLevel2 = st.activeSecIdx !== null && sections[st.activeSecIdx];
    const activeSec = isLevel2 ? sections[st.activeSecIdx] : null;
    const cards = [];

    if (isLevel2) {{
      cards.push({{
        kind: "back",
        label: "← INDIETRO (" + activeSec.label + ")",
        accent: theme.joint,
      }});
      const subItems = Array.isArray(activeSec.items) ? activeSec.items : [];
      subItems.forEach((rawItem, sIdx) => {{
        cards.push({{
          kind: "sub",
          index: sIdx,
          text: String(rawItem),
          label: String(rawItem),
          isModules: Boolean(activeSec.isModules),
          active: st.activeSubIdx === sIdx,
        }});
      }});
    }} else {{
      sections.forEach((sec, idx) => {{
        const hasChildren = Array.isArray(sec.items) && sec.items.length > 0 && !sec.directAction;
        const suffix = hasChildren ? "  ▸ (" + sec.items.length + ")" : "";
        cards.push({{
          kind: "sec",
          index: idx,
          section: sec,
          label: sec.label + suffix,
          pct: sec.pct,
          accent: sec.directAction ? theme.accent : theme.steel,
        }});
      }});
    }}

    // Arrange callouts on the side of the clicked sector (left or right), vertically anchored near it
    const isLeft = side === "left";
    const useTwoCols = cards.length > 9 && w >= 720;
    const cols = useTwoCols ? 2 : 1;
    const rowsPerCol = Math.ceil(cards.length / cols);
    const availWidth = Math.max(210, w * (useTwoCols ? 0.46 : 0.36));
    const colGap = 12;
    const cardW = useTwoCols
      ? Math.max(150, Math.min(240, (availWidth - colGap) / 2))
      : Math.max(200, Math.min(330, availWidth));
    const totalW = cols * cardW + (cols - 1) * colGap;
    const panelX = isLeft
      ? Math.max(18, Math.min(anchorScreenX - totalW - 30, w * 0.54 - totalW))
      : Math.min(w - totalW - 18, Math.max(anchorScreenX + 30, w * 0.46));

    const cardH = Math.min(32, Math.max(22, Math.floor((h - 110) / Math.max(1, rowsPerCol)) - 6));
    const rowGap = 6;
    const totalH = rowsPerCol * cardH + Math.max(0, rowsPerCol - 1) * rowGap;
    const startY = Math.max(46, Math.min(h - totalH - 44, anchorScreenY - totalH * 0.5));

    // Bent 45° + horizontal Iron-Man leader line from sector anchor to callout spine
    const railX = isLeft ? panelX + totalW + 14 : panelX - 14;
    const midY = startY + totalH * 0.5;
    const bend = Math.min(34, Math.abs(midY - anchorScreenY) * 0.55);
    const elbowX = isLeft
      ? Math.min(anchorScreenX - 14, railX + bend)
      : Math.max(anchorScreenX + 14, railX - bend);

    ctx.save();
    ctx.strokeStyle = theme.joint;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(anchorScreenX, anchorScreenY, 4, 0, Math.PI * 2);
    ctx.fillStyle = theme.joint;
    ctx.fill();

    ctx.beginPath();
    ctx.moveTo(anchorScreenX, anchorScreenY);
    ctx.lineTo(elbowX, midY);
    ctx.lineTo(railX, midY);
    ctx.stroke();

    // Vertical spine facing the ring
    ctx.strokeStyle = "rgba(0, 212, 255, 0.55)";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(railX, startY + cardH * 0.5);
    ctx.lineTo(railX, startY + totalH - cardH * 0.5);
    ctx.stroke();
    ctx.restore();

    cards.forEach((c, idx) => {{
      const col = useTwoCols ? Math.floor(idx / rowsPerCol) : 0;
      const row = useTwoCols ? idx % rowsPerCol : idx;
      const cx = panelX + col * (cardW + colGap);
      const cy = startY + row * (cardH + rowGap);
      const hovered = st.mx >= cx && st.mx <= cx + cardW && st.my >= cy && st.my <= cy + cardH;
      if (hovered) st.hoverTarget = {{ kind: "card", label: c.label }};

      // Connector tick from spine into the nearest card column edge
      if ((isLeft && col === cols - 1) || (!isLeft && col === 0)) {{
        const tickX = isLeft ? cx + cardW : cx;
        ctx.strokeStyle = hovered ? theme.joint : "rgba(58, 134, 183, 0.7)";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(railX, cy + cardH * 0.5);
        ctx.lineTo(tickX, cy + cardH * 0.5);
        ctx.stroke();
      }}

      // Horizontal Iron-Man chamfered pill card
      const bevel = 6;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(cx + bevel, cy);
      ctx.lineTo(cx + cardW, cy);
      ctx.lineTo(cx + cardW, cy + cardH - bevel);
      ctx.lineTo(cx + cardW - bevel, cy + cardH);
      ctx.lineTo(cx, cy + cardH);
      ctx.lineTo(cx, cy + bevel);
      ctx.closePath();

      ctx.fillStyle = hovered
        ? "rgba(24, 72, 114, 0.96)"
        : c.active
        ? "rgba(20, 62, 100, 0.94)"
        : "rgba(5, 14, 26, 0.92)";
      ctx.fill();
      ctx.strokeStyle = c.kind === "back" || c.active
        ? theme.joint
        : hovered
        ? theme.accent
        : theme.steel;
      ctx.lineWidth = hovered || c.active || c.kind === "back" ? 1.6 : 1.1;
      ctx.stroke();

      // Optional live telemetry mini-bar inside telemetry cards
      if (typeof c.pct === "number" && c.pct > 0) {{
        const barCol = c.pct > 90 ? "#ff3355" : c.pct > 75 ? "#ff8c2b" : theme.accent;
        ctx.fillStyle = barCol;
        ctx.fillRect(cx + 2, cy + cardH - 3, Math.max(4, (cardW - 6) * Math.min(100, c.pct) / 100), 2);
      }}

      ctx.fillStyle = c.kind === "back" ? theme.joint : hovered || c.active ? "#ffffff" : "#d0efff";
      ctx.font = (c.kind === "back" || hovered ? "bold " : "") + "11px Consolas, monospace";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(c.label, cx + 10, cy + cardH * 0.5, cardW - 18);
      ctx.restore();

      st.cardHitBoxes.push({{
        x: cx,
        y: cy,
        w: cardW,
        h: cardH,
        card: c,
      }});
    }});
  }}

  function drawPreviewCallout(anchorScreenX, anchorScreenY, sector, theme) {{
    const w = st.width;
    const h = st.height;
    const onRight = anchorScreenX >= w * 0.5;
    const boxW = Math.min(240, w * 0.30);
    const boxH = 44;
    const bx = onRight
      ? Math.min(w - boxW - 16, anchorScreenX + 26)
      : Math.max(16, anchorScreenX - boxW - 26);
    const by = Math.max(42, Math.min(h - boxH - 42, anchorScreenY - boxH * 0.5));
    const edgeX = onRight ? bx : bx + boxW;

    ctx.save();
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(anchorScreenX, anchorScreenY);
    ctx.lineTo(edgeX, by + boxH * 0.5);
    ctx.stroke();

    ctx.fillStyle = "rgba(5, 14, 26, 0.92)";
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.roundRect(bx, by, boxW, boxH, 4);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = theme.joint;
    ctx.font = "bold 11px Consolas, monospace";
    ctx.textAlign = "left";
    ctx.fillText(sector.short + " · CLICK PER APRIRE", bx + 10, by + 16, boxW - 20);
    ctx.fillStyle = "#b8e6ff";
    ctx.font = "10px Consolas, monospace";
    ctx.fillText(sector.preview, bx + 10, by + 32, boxW - 20);
    ctx.restore();
  }}

  function drawRoboticFrame() {{
    const w = st.width;
    const h = st.height;
    const baseMaxR = Math.min(w, h) * 0.44;
    const theme = activeTheme();

    ctx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);

    st.zoom += (st.targetZoom - st.zoom) * 0.18;
    const targetFit = st.openArc ? 0.88 : 1.0;
    st.autoFit += (targetFit - st.autoFit) * 0.16;
    const shiftMag = Math.min(w * 0.17, 165);
    const targetShiftX = st.openArc ? (st.openSide === "left" ? shiftMag : -shiftMag) : 0;
    st.shiftX += (targetShiftX - st.shiftX) * 0.16;

    const effScale = st.zoom * st.autoFit;

    // Pure black background
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, w, h);
    drawNeuralNetwork(w, h);

    const originX = w * 0.5 + st.shiftX + st.panX;
    const originY = h * 0.5 + st.panY;
    const wx = (st.mx - originX) / effScale;
    const wy = (st.my - originY) / effScale;
    const dist = Math.hypot(wx, wy);
    const mAng = Math.atan2(wy, wx);

    ctx.save();
    ctx.translate(originX, originY);
    ctx.scale(effScale, effScale);

    const rCore = baseMaxR * 0.24;
    const rTelIn = baseMaxR * 0.29;
    const rTelOut = baseMaxR * 0.41;
    const rOutIn = baseMaxR * 0.46;
    const rOutOut = baseMaxR * 0.65;

    const overCore = dist <= rCore;
    st.hoverCore += ((overCore ? 1 : 0) - st.hoverCore) * 0.18;

    // Subtle steel-blue / semantic radial glow behind rings only
    const halo = ctx.createRadialGradient(0, 0, rCore * 0.4, 0, 0, rOutOut * 1.3);
    halo.addColorStop(0, theme.glow);
    halo.addColorStop(0.6, "rgba(18, 56, 92, 0.10)");
    halo.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(0, 0, rOutOut * 1.3, 0, Math.PI * 2);
    ctx.fill();

    // Precision outer calibration ticks every 15°
    ctx.strokeStyle = "rgba(96, 176, 228, 0.25)";
    ctx.lineWidth = 1.0;
    for (let d = 0; d < 24; d++) {{
      const ca = (d / 24) * Math.PI * 2 + st.t * 0.04;
      const len = d % 3 === 0 ? 8 : 4;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ca) * (rOutOut + 6), Math.sin(ca) * (rOutOut + 6));
      ctx.lineTo(Math.cos(ca) * (rOutOut + 6 + len), Math.sin(ca) * (rOutOut + 6 + len));
      ctx.stroke();
    }}

    st.ringHitRegions = [];
    st.cardHitBoxes = [];
    let currentHover = null;
    let previewSector = null;
    let openAnchorWorld = {{ x: rOutOut, y: 0 }};

    // ── RING 2: Outer 4 Robotic Sectors (DATI, SISTEMA, PLUGINS, AZIONI RAPIDE) ─
    const outStep = (Math.PI * 2) / OUTER_SECTORS.length;
    const outGap = 0.11;
    OUTER_SECTORS.forEach((sec, idx) => {{
      const a0 = -Math.PI * 0.75 + idx * outStep + outGap * 0.5;
      const a1 = -Math.PI * 0.75 + (idx + 1) * outStep - outGap * 0.5;
      const mid = (a0 + a1) * 0.5;
      const isAct = st.openArc === sec.id;
      const hit = dist >= rOutIn && dist <= rOutOut + 8 && angleInArc(mAng, a0, a1);
      if (hit) {{
        currentHover = {{ kind: "outer", id: sec.id, label: sec.short + " · " + sec.preview }};
        if (!st.openArc) {{
          previewSector = {{
            sector: sec,
            wx: Math.cos(mid) * (rOutOut + 4),
            wy: Math.sin(mid) * (rOutOut + 4),
          }};
        }}
      }}
      if (isAct) {{
        let anchorAng = mid;
        if (sec.id === "dati") {{
          anchorAng = mid + (st.openSide === "left" ? -0.22 : 0.22);
        }} else if (sec.id === "plugins") {{
          anchorAng = mid + (st.openSide === "left" ? 0.22 : -0.22);
        }}
        openAnchorWorld = {{
          x: Math.cos(anchorAng) * (rOutOut + 6),
          y: Math.sin(anchorAng) * (rOutOut + 6),
        }};
      }}

      drawSegmentedWedge(rOutIn, rOutOut + (hit || isAct ? 5 : 0), a0, a1, {{
        hovered: hit,
        active: isAct,
        joints: true,
      }}, theme);

      st.ringHitRegions.push({{
        kind: "panel",
        id: sec.id,
        rIn: rOutIn,
        rOut: rOutOut + 10,
        a0,
        a1,
      }});

      const rLbl = (rOutIn + rOutOut) * 0.5;
      drawArcLabel(
        rLbl,
        mid,
        sec.short,
        isAct ? theme.joint : hit ? "#ffffff" : "#bce8ff",
        "bold 10.5px Consolas, monospace",
        Math.max(40, rLbl * (a1 - a0) * 0.88)
      );
    }});

    // ── RING 1: Thin 8-Tick Telemetry Ring (CPU, MEM, NET, GPU, TMP, UP, PROC, OS) ─
    const telStep = (Math.PI * 2) / METRIC_ORDER.length;
    const telGap = 0.06;
    METRIC_ORDER.forEach((key, idx) => {{
      const a0 = -Math.PI / 2 + idx * telStep + telGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * telStep - telGap * 0.5;
      const mid = (a0 + a1) * 0.5;
      const hit = dist >= rTelIn && dist <= rTelOut && angleInArc(mAng, a0, a1);
      const info = st.metrics[key] || {{ pct: 0, text: "N/D" }};
      const pct = Math.max(0, Math.min(100, Number(info.pct) || 0));

      if (hit) {{
        currentHover = {{ kind: "telemetry", id: key, label: key + ": " + info.text + " (" + Math.round(pct) + "%)" }};
      }}
      if (st.openArc === "telemetry" && st.activeSecIdx === idx) {{
        openAnchorWorld = {{
          x: Math.cos(mid) * (rTelOut + 4),
          y: Math.sin(mid) * (rTelOut + 4),
        }};
      }}

      drawSegmentedWedge(rTelIn, rTelOut, a0, a1, {{
        hovered: hit,
        active: st.openArc === "telemetry" && st.activeSecIdx === idx,
        joints: false,
      }}, theme);

      st.ringHitRegions.push({{
        kind: "telemetry",
        id: key,
        index: idx,
        rIn: rTelIn,
        rOut: rTelOut,
        a0,
        a1,
      }});

      if (pct > 0) {{
        const span = (a1 - a0) * (pct / 100);
        const barCol = pct > 90 ? "#ff3355" : pct > 75 ? "#ff8c2b" : theme.accent;
        ctx.strokeStyle = barCol;
        ctx.lineWidth = 2.8;
        ctx.beginPath();
        ctx.arc(0, 0, rTelIn + 3.5, a0 + 0.025, a0 + Math.max(0.025, span - 0.02));
        ctx.stroke();
      }}

      drawArcLabel(rTelIn + (rTelOut - rTelIn) * 0.65, mid, key, "#88d0f8", "bold 8px Consolas, monospace", 42);
      drawArcLabel(
        rTelIn + (rTelOut - rTelIn) * 0.34,
        mid,
        String(info.text || "N/D").slice(0, 7),
        "#ffffff",
        "bold 8px Consolas, monospace",
        42
      );
    }});

    // ── RING 0: Center Core Circle (Clock -> Hover reveals JARVIS above clock) ─
    ctx.save();
    ctx.rotate(st.t * 0.45);
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 2.0;
    ctx.setLineDash([14, 8, 5, 8]);
    ctx.beginPath();
    ctx.arc(0, 0, rCore + 4, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    const tickCount = 36;
    for (let i = 0; i < tickCount; i++) {{
      const a = (i / tickCount) * Math.PI * 2 - st.t * 0.28;
      const wave = 0.35 + 0.65 * Math.abs(Math.sin(i * 0.75 + st.t * 4.5));
      const len = 3 + wave * st.amp * 9;
      ctx.strokeStyle = i % 3 === 0 ? theme.joint : theme.accent;
      ctx.globalAlpha = i % 3 === 0 ? 0.72 : 0.65;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * (rCore - len - 3), Math.sin(a) * (rCore - len - 3));
      ctx.lineTo(Math.cos(a) * (rCore - 3), Math.sin(a) * (rCore - 3));
      ctx.stroke();
    }}
    ctx.globalAlpha = 1;

    const coreGrad = ctx.createRadialGradient(0, -rCore * 0.2, 3, 0, 0, rCore);
    coreGrad.addColorStop(0, st.hoverCore > 0.2 ? "#164066" : "#0b2238");
    coreGrad.addColorStop(0.75, "#051220");
    coreGrad.addColorStop(1, "#020810");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(0, 0, rCore, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = st.hoverCore > 0.2 ? theme.joint : theme.accent;
    ctx.lineWidth = 2.2;
    ctx.stroke();

    st.ringHitRegions.push({{
      kind: "core",
      id: "core",
      rIn: 0,
      rOut: rCore,
      a0: -Math.PI,
      a1: Math.PI,
    }});

    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const ss = String(now.getSeconds()).padStart(2, "0");
    const clockStr = hh + ":" + mm + ":" + ss;

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (st.hoverCore > 0.08) {{
      ctx.save();
      ctx.globalAlpha = Math.min(1, st.hoverCore * 1.4);
      const lift = st.hoverCore * Math.min(14, rCore * 0.25);
      ctx.fillStyle = theme.joint;
      ctx.font = "bold " + Math.max(13, Math.round(rCore * 0.28)) + "px Consolas, monospace";
      ctx.fillText("JARVIS", 0, -lift * 0.95);
      ctx.restore();

      const drop = st.hoverCore * Math.min(12, rCore * 0.22);
      ctx.fillStyle = "#e6f6ff";
      ctx.font = "bold " + Math.max(10, Math.round(rCore * 0.21)) + "px Consolas, monospace";
      ctx.fillText(clockStr, 0, drop);
    }} else {{
      ctx.fillStyle = "#d4f2ff";
      ctx.font = "bold " + Math.max(13, Math.round(rCore * 0.27)) + "px Consolas, monospace";
      ctx.fillText(clockStr, 0, 0);
    }}

    ctx.restore();

    // Draw Iron-Man horizontal callouts & leader lines in clean screen coordinates
    st.hoverTarget = currentHover;
    if (st.openArc) {{
      const ax = originX + openAnchorWorld.x * effScale;
      const ay = originY + openAnchorWorld.y * effScale;
      drawIronManCallouts(ax, ay, st.openSide, theme);
    }} else if (previewSector) {{
      const px = originX + previewSector.wx * effScale;
      const py = originY + previewSector.wy * effScale;
      drawPreviewCallout(px, py, previewSector.sector, theme);
    }}

    // Crisp status footer pill inside canvas when a detail string is selected
    const bannerText = (st.hoverTarget && st.hoverTarget.label) || st.detailText;
    if (bannerText) {{
      ctx.save();
      const bw = Math.min(w - 36, 620);
      const bh = 26;
      const bx = (w - bw) * 0.5;
      const by = h - bh - 8;
      ctx.fillStyle = "rgba(4, 14, 24, 0.90)";
      ctx.strokeStyle = theme.steel;
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.roundRect(bx, by, bw, bh, 4);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#e2f6ff";
      ctx.font = "bold 11px Consolas, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(bannerText, w * 0.5, by + 13, bw - 20);
      ctx.restore();
    }}

    canvas.style.cursor = st.hoverTarget ? "pointer" : overCore ? "pointer" : "grab";
  }}

  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {{
    drag = {{ x: e.clientX, y: e.clientY, startPanX: st.panX, startPanY: st.panY, moved: 0 }};
  }});
  window.addEventListener("pointermove", (e) => {{
    const rect = canvas.getBoundingClientRect();
    st.mx = e.clientX - rect.left;
    st.my = e.clientY - rect.top;
    if (drag) {{
      const dx = e.clientX - drag.x;
      const dy = e.clientY - drag.y;
      drag.moved = Math.hypot(dx, dy);
      if (drag.moved > 8) {{
        canvas.classList.add("panning");
        st.panX = drag.startPanX + dx;
        st.panY = drag.startPanY + dy;
      }}
    }}
  }});
  window.addEventListener("pointerup", (e) => {{
    canvas.classList.remove("panning");
    if (!drag) return;
    const moved = drag.moved;
    drag = null;
    if (moved > 8) return;

    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;

    // 1. Check horizontal Iron-Man callout cards first (screen space)
    for (let i = st.cardHitBoxes.length - 1; i >= 0; i--) {{
      const box = st.cardHitBoxes[i];
      if (sx >= box.x && sx <= box.x + box.w && sy >= box.y && sy <= box.y + box.h) {{
        const c = box.card;
        if (c.kind === "back") {{
          st.activeSecIdx = null;
          st.activeSubIdx = null;
          st.detailText = (st.openArc || "").toUpperCase();
          return;
        }}
        if (c.kind === "sec") {{
          const sec = c.section;
          if (sec && sec.directAction === "export_json") {{
            st.detailText = "Esportazione JSON avviata...";
            emit({{ type: "export_json" }});
            return;
          }}
          if (sec && sec.directAction) {{
            st.detailText = sec.label;
            emit({{ type: "system_action", action: sec.directAction }});
            return;
          }}
          st.activeSecIdx = c.index;
          st.activeSubIdx = null;
          st.detailText = sec ? sec.label + " (" + (sec.items ? sec.items.length : 0) + " voci)" : "";
          return;
        }}
        if (c.kind === "sub") {{
          st.activeSubIdx = c.index;
          st.detailText = c.text;
          if (c.isModules && MODULES[c.index]) {{
            const mod = MODULES[c.index];
            st.detailText = "#" + mod.rk + " " + mod.nm + " — " + mod.d;
            emit({{ type: "pick", id: mod.id }});
          }}
          return;
        }}
      }}
    }}

    // 2. Check robotic ring segments (world space)
    const effScale = st.zoom * st.autoFit;
    const wx = (sx - (st.width * 0.5 + st.shiftX + st.panX)) / effScale;
    const wy = (sy - (st.height * 0.5 + st.panY)) / effScale;
    const dist = Math.hypot(wx, wy);
    const ang = Math.atan2(wy, wx);

    for (let i = st.ringHitRegions.length - 1; i >= 0; i--) {{
      const reg = st.ringHitRegions[i];
      if (dist >= reg.rIn && dist <= reg.rOut && angleInArc(ang, reg.a0, reg.a1)) {{
        if (reg.kind === "core") {{
          st.openArc = null;
          st.activeSecIdx = null;
          st.activeSubIdx = null;
          st.detailText = "";
          return;
        }}
        if (reg.kind === "panel") {{
          if (st.openArc === reg.id) {{
            st.openArc = null;
            st.activeSecIdx = null;
            st.activeSubIdx = null;
            st.detailText = "";
          }} else {{
            st.openArc = reg.id;
            if (reg.id === "azioni") {{
              st.openSide = "left";
            }} else if (reg.id === "sistema") {{
              st.openSide = "right";
            }} else {{
              st.openSide = wx < 0 ? "left" : "right";
            }}
            st.activeSecIdx = null;
            st.activeSubIdx = null;
            st.detailText = reg.id.toUpperCase() + " · Seleziona un elemento";
          }}
          return;
        }}
        if (reg.kind === "telemetry") {{
          st.openArc = "telemetry";
          st.openSide = wx < 0 ? "left" : "right";
          st.activeSecIdx = reg.index;
          st.activeSubIdx = null;
          const info = st.metrics[reg.id] || {{ text: "N/D" }};
          st.detailText = reg.id + ": " + info.text;
          return;
        }}
      }}
    }}
  }});

  canvas.addEventListener("dblclick", (e) => {{
    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const effScale = st.zoom * st.autoFit;
    const wx = (sx - (st.width * 0.5 + st.shiftX + st.panX)) / effScale;
    const wy = (sy - (st.height * 0.5 + st.panY)) / effScale;
    if (Math.hypot(wx, wy) > Math.min(st.width, st.height) * 0.5) {{
      resetView();
    }}
  }});

  canvas.addEventListener("wheel", (e) => {{
    e.preventDefault();
    setZoom(st.targetZoom + (e.deltaY < 0 ? 0.14 : -0.14));
  }}, {{ passive: false }});

  let rafId = 0;
  let lastTs = performance.now();
  function loop(now) {{
    if (st.paused) {{
      rafId = 0;
      return;
    }}
    const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
    lastTs = now;
    st.t += dt;
    drawRoboticFrame();
    rafId = requestAnimationFrame(loop);
  }}

  function ensureRunning() {{
    if (!st.paused && !rafId) {{
      lastTs = performance.now();
      rafId = requestAnimationFrame(loop);
    }}
  }}

  window.jarvisStage = {{
    pick(id) {{
      if (id && BY_ID[id]) st.selectedId = id;
    }},
    openSystem(id) {{
      st.viewId = id && id !== "core" && BY_ID[id] ? id : null;
    }},
    triggerPulse(_srcId, _dstId) {{}},
    setAmp(level) {{
      const v = Number(level);
      if (Number.isFinite(v)) st.amp = Math.max(0, Math.min(1, v));
    }},
    setTopView(_on) {{}},
    setState(name) {{
      st.sysState = String(name || "IDLE").toUpperCase();
      stateBadge.textContent = "STATO · " + st.sysState;
      const th = activeTheme();
      stateBadge.style.color = th.accent;
      stateBadge.style.borderColor = th.accent;
    }},
    setStats(cpu, ram, gpu) {{
      if (cpu !== null && cpu !== undefined && Number.isFinite(Number(cpu))) {{
        st.metrics.CPU = {{ pct: Number(cpu), text: Math.round(Number(cpu)) + "%" }};
      }}
      if (ram !== null && ram !== undefined && Number.isFinite(Number(ram))) {{
        st.metrics.MEM = {{ pct: Number(ram), text: Math.round(Number(ram)) + "%" }};
      }}
      if (gpu !== null && gpu !== undefined && Number.isFinite(Number(gpu))) {{
        st.metrics.GPU = {{ pct: Number(gpu), text: Math.round(Number(gpu)) + "%" }};
      }}
    }},
    setFullStats(metrics) {{
      if (!metrics || typeof metrics !== "object") return;
      METRIC_ORDER.forEach((k) => {{
        const entry = metrics[k];
        if (entry && typeof entry === "object") {{
          st.metrics[k] = {{
            pct: Number.isFinite(Number(entry.pct)) ? Number(entry.pct) : 0,
            text: String(entry.text !== undefined ? entry.text : "N/D"),
          }};
        }}
      }});
    }},
    setPlugins(items) {{
      st.plugins = Array.isArray(items) ? items.slice(0, 24) : [];
    }},
    setActivePanel(panelId) {{
      const key = normalizeRingKey(panelId);
      st.openArc = key || null;
      st.activeSecIdx = null;
      st.activeSubIdx = null;
    }},
    openRing(ringId, section, subIndex) {{
      const key = normalizeRingKey(ringId);
      if (!key || key === "close" || key === "none") {{
        st.openArc = null;
        st.activeSecIdx = null;
        st.activeSubIdx = null;
        st.detailText = "";
        return;
      }}
      st.openArc = key;
      st.openSide = key === "azioni" ? "left" : "right";
      st.activeSecIdx = null;
      st.activeSubIdx = null;
      const secs = buildArcSections(key);
      if (section !== null && section !== undefined && section !== "") {{
        let idx = -1;
        if (typeof section === "number" && Number.isInteger(section)) {{
          if (section >= 0 && section < secs.length) idx = section;
        }} else {{
          const q = String(section).trim().toLowerCase();
          idx = secs.findIndex(
            (s) =>
              String(s.id || "").toLowerCase() === q ||
              String(s.label || "").toLowerCase().includes(q)
          );
        }}
        if (idx >= 0 && secs[idx]) {{
          st.activeSecIdx = idx;
          st.detailText = secs[idx].label || "";
          const items = Array.isArray(secs[idx].items) ? secs[idx].items : [];
          if (
            typeof subIndex === "number" &&
            Number.isInteger(subIndex) &&
            subIndex >= 0 &&
            subIndex < items.length
          ) {{
            st.activeSubIdx = subIndex;
            st.detailText = String(items[subIndex]);
          }}
        }}
      }} else {{
        st.detailText = key.toUpperCase() + " · Seleziona un elemento";
      }}
    }},
    setZoom(level, delta, reset) {{
      if (reset) {{
        resetView();
        return;
      }}
      if (typeof level === "number" && Number.isFinite(level)) {{
        setZoom(level);
        return;
      }}
      if (typeof delta === "number" && Number.isFinite(delta)) {{
        setZoom(st.targetZoom + delta);
      }}
    }},
    setPaused(paused) {{
      st.paused = Boolean(paused);
      if (!st.paused) ensureRunning();
    }},
  }};

  ensureRunning();
}})();
</script>
</body>
</html>
"""


class _HybridCenterPage(QWebEnginePage):
    """Restricted local-only WebEngine page that relays ``HYBRID_MSG:`` events."""

    def __init__(self, parent, on_message: Callable[[dict[str, Any]], None]) -> None:
        super().__init__(parent)
        self._on_message = on_message

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):  # noqa: N802
        scheme = url.scheme().casefold()
        if scheme in {"about", "data"}:
            return super().acceptNavigationRequest(url, navigation_type, is_main_frame)
        return False

    def javaScriptConsoleMessage(self, level, message, line_number, source_id):  # noqa: N802
        payload = parse_hybrid_console_message(message)
        if payload is not None:
            QTimer.singleShot(0, lambda p=payload: self._on_message(p))
            return
        super().javaScriptConsoleMessage(level, message, line_number, source_id)


class HybridHtmlCenterView(QWebEngineView):
    """HTML5 Canvas robotic rings stage hosted inside NativeJarvisHud."""

    _js_dispatch_sig = pyqtSignal(str, tuple)

    def __init__(
        self,
        modules: list[dict[str, Any]],
        dependencies: dict[str, list[str]],
        data_sections: list[dict[str, Any]] | None = None,
        *,
        on_message: Callable[[dict[str, Any]], None],
        on_fatal_fallback: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules
        self._dependencies = dependencies
        self._data_sections = data_sections or []
        self._on_message = on_message
        self._on_fatal_fallback = on_fatal_fallback
        self._loaded = False
        self._retries = 0
        self._shutdown = False
        self._pending_calls: dict[str, tuple[Any, ...]] = {}

        page = _HybridCenterPage(self, on_message)
        page.setBackgroundColor(QColor("#000000"))
        self.setPage(page)
        self.setMinimumSize(360, 300)

        self._js_dispatch_sig.connect(
            self._execute_js_on_gui_thread, Qt.ConnectionType.QueuedConnection
        )
        self.loadFinished.connect(self._on_load_finished)
        self.renderProcessTerminated.connect(self._on_render_terminated)
        self._load_stage_html()

    def _load_stage_html(self) -> None:
        self._loaded = False
        html = build_hybrid_center_html(
            self._modules,
            self._dependencies,
            self._data_sections,
        )
        self.setHtml(html, QUrl("about:blank"))

    def _on_load_finished(self, succeeded: bool) -> None:
        if not succeeded or self._shutdown:
            return
        self._loaded = True
        self._retries = 0
        queued = list(self._pending_calls.items())
        self._pending_calls.clear()
        for method, args in queued:
            self._call_js(method, *args)

    def _on_render_terminated(self, status, exit_code: int) -> None:
        if self._shutdown:
            return
        if status == QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            return
        self._retries += 1
        if self._retries <= 2:
            _LOG.warning(
                "[HUD] Hybrid HTML center crashed (code=%s); reloading (%s/2)",
                exit_code,
                self._retries,
            )
            self._load_stage_html()
            return
        _LOG.error(
            "[HUD] Hybrid HTML center crashed repeatedly (code=%s); switching to native 2D Safe",
            exit_code,
        )
        if callable(self._on_fatal_fallback):
            self._on_fatal_fallback()

    def _execute_js_on_gui_thread(self, method: str, args: tuple[Any, ...]) -> None:
        if self._shutdown:
            return
        if not self._loaded:
            self._pending_calls[method] = args
            return
        try:
            page = self.page()
            if page is None:
                return
            encoded_args = ", ".join(json.dumps(arg) for arg in args)
            script = f"window.jarvisStage && window.jarvisStage.{method}({encoded_args});"
            page.runJavaScript(script)
        except RuntimeError:
            return

    def _call_js(self, method: str, *args: Any) -> None:
        if self._shutdown:
            return
        if QThread.currentThread() is not self.thread():
            self._js_dispatch_sig.emit(method, args)
            return
        self._execute_js_on_gui_thread(method, args)

    def pick(self, module_id: str) -> None:
        self._call_js("pick", module_id)

    def open_system(self, module_id: str | None) -> None:
        self._call_js("openSystem", module_id)

    def trigger_pulse(self, src_id: str, dst_id: str) -> None:
        self._call_js("triggerPulse", src_id, dst_id)

    def set_amp(self, level: float) -> None:
        self._call_js("setAmp", max(0.0, min(1.0, float(level))))

    def set_top_view(self, on: bool) -> None:
        self._call_js("setTopView", bool(on))

    def set_state(self, state: str) -> None:
        self._call_js("setState", str(state or "IDLE"))

    def set_stats(self, cpu: Any, ram: Any, gpu: Any) -> None:
        self._call_js("setStats", cpu, ram, gpu)

    def set_full_stats(self, metrics: dict[str, dict[str, Any]]) -> None:
        self._call_js("setFullStats", metrics)

    def set_plugins(self, items: list[dict[str, Any]] | list[str]) -> None:
        self._call_js("setPlugins", list(items or []))

    def set_active_panel(self, panel: str | None) -> None:
        self._call_js("setActivePanel", panel)

    def open_ring(
        self,
        ring_id: str | None,
        section: int | str | None = None,
        sub_index: int | None = None,
    ) -> None:
        self._call_js("openRing", ring_id, section, sub_index)

    def close_ring(self) -> None:
        self._call_js("openRing", None, None, None)

    def set_zoom(
        self,
        *,
        level: float | None = None,
        delta: float | None = None,
        reset: bool = False,
    ) -> None:
        self._call_js("setZoom", level, delta, bool(reset))

    def set_paused(self, paused: bool) -> None:
        self._call_js("setPaused", bool(paused))

    def shutdown(self) -> None:
        self._shutdown = True
        self._pending_calls.clear()
