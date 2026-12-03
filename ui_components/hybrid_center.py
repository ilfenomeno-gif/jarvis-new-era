"""Self-contained HTML5 Robotic Metallic-Blue Rings center stage with zoom & fan-out arcs."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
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
    """Build the pure-black + metallic-blue robotic rings UI with clickable arc menus & zoom."""
    safe_modules = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    safe_deps = json.dumps(dependencies, ensure_ascii=False).replace("</", "<\\/")
    safe_sections = json.dumps(data_sections or [], ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JARVIS Robotic Core</title>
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
    color: #8fd3ff;
  }}
  .ctl-btn {{
    cursor: pointer;
  }}
  .ctl-btn:hover {{
    border-color: #a8e6ff;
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
<div id="hintBadge">CLICCA UN ANELLO PER APRIRE LE SEZIONI · ROTELLA: ZOOM · TRASCINA: MUOVI</div>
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

  const PANELS = [
    {{ id: "dati", label: "DATI" }},
    {{ id: "sistema", label: "SISTEMA" }},
    {{ id: "plugins", label: "PLUGINS & CONNECTIONS" }},
  ];

  const ACTIONS = [
    {{ id: "remote", short: "REMOTE", label: "REMOTE CONTROL" }},
    {{ id: "fullscreen", short: "FULLSCR", label: "FULLSCREEN" }},
    {{ id: "desktop_shortcut", short: "SHORTCUT", label: "CREATE DESKTOP SHORTCUT" }},
    {{ id: "autostart", short: "AUTO:OFF", label: "AUTO-START: OFF" }},
    {{ id: "customize", short: "CUSTOM", label: "CUSTOMISE ASSISTANT" }},
    {{ id: "audio", short: "AUDIO", label: "AUDIO DEVICES" }},
    {{ id: "memory", short: "MEMORY", label: "MEMORY" }},
    {{ id: "plugins", short: "PLUGINS", label: "PLUGINS" }},
    {{ id: "dictation", short: "DICTATE", label: "OFFLINE DICTATION" }},
    {{ id: "gev", short: "GEV", label: "GOD'S EYE VIEW" }},
    {{ id: "whiteboard", short: "LAVAGNA", label: "LAVAGNA" }},
    {{ id: "toggle_2d_safe", short: "2D SAFE", label: "2D SAFE" }},
  ];

  const METRIC_ORDER = ["CPU", "MEM", "NET", "GPU", "TMP", "UP", "PROC", "OS"];
  const PALETTE_ITEMS = [
    "Sfondo puro #000000",
    "Blu acciaio scuro #0c2236",
    "Blu robotico #1d4e78",
    "Blu metallico #3a86b7",
    "Riflesso ciano #66b8e8",
    "Bagliore attivo #a6dcff",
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
    openArc: null,        // null | "dati" | "sistema" | "plugins" | "telemetry"
    activeSecIdx: null,   // level-2 section index inside openArc
    activeSubIdx: null,   // level-3 sub-item index
    detailText: "",
    plugins: [],
    zoom: 1.0,
    targetZoom: 1.0,
    autoFit: 1.0,
    panX: 0,
    panY: 0,
    mx: -9999,
    my: -9999,
    hoverCore: 0,
    hoverOuter: 0,
    arcAnim: 0,
    subAnim: 0,
    hoverTarget: null,
    metrics: {{
      CPU: {{ pct: 0, text: "0%" }},
      MEM: {{ pct: 0, text: "0%" }},
      NET: {{ pct: 0, text: "0 B/s" }},
      GPU: {{ pct: 0, text: "0%" }},
      TMP: {{ pct: 0, text: "N/D" }},
      UP: {{ pct: 0, text: "0h" }},
      PROC: {{ pct: 0, text: "0" }},
      OS: {{ pct: 100, text: "WIN" }},
    }},
    hitRegions: [],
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
    st.width = Math.max(240, window.innerWidth || canvas.clientWidth || 960);
    st.height = Math.max(220, window.innerHeight || canvas.clientHeight || 620);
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

  function drawSegmentedWedge(rIn, rOut, a0, a1, opts) {{
    const mid = (a0 + a1) * 0.5;
    const isHov = Boolean(opts.hovered);
    const isAct = Boolean(opts.active);

    ctx.save();
    ctx.beginPath();
    ctx.arc(0, 0, rOut, a0, a1);
    ctx.arc(0, 0, rIn, a1, a0, true);
    ctx.closePath();

    const g = ctx.createRadialGradient(0, 0, rIn, 0, 0, rOut);
    if (isHov || isAct) {{
      g.addColorStop(0, "rgba(28, 88, 138, 0.94)");
      g.addColorStop(0.55, "rgba(58, 140, 204, 0.96)");
      g.addColorStop(1, "rgba(18, 56, 90, 0.94)");
    }} else {{
      g.addColorStop(0, "rgba(8, 22, 38, 0.93)");
      g.addColorStop(0.55, "rgba(22, 58, 92, 0.92)");
      g.addColorStop(1, "rgba(7, 19, 32, 0.95)");
    }}
    ctx.fillStyle = g;
    ctx.fill();

    ctx.strokeStyle = isAct ? "#a8e8ff" : isHov ? "#c8f2ff" : "#3a86b7";
    ctx.lineWidth = isAct || isHov ? 2.0 : 1.2;
    ctx.stroke();

    ctx.strokeStyle = isHov || isAct ? "rgba(205, 244, 255, 0.78)" : "rgba(112, 184, 232, 0.34)";
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.arc(0, 0, rOut - 2.2, a0 + 0.015, a1 - 0.015);
    ctx.stroke();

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
    if (arcId === "dati") {{
      const list = [
        {{ id: "sec_palette", label: "PALETTE HUD", items: PALETTE_ITEMS }},
        {{ id: "sec_modules", label: "MODULI (" + MODULES.length + ")", isModules: true, items: MODULES.map((m) => m.nm) }},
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
    if (arcId === "sistema") {{
      return ACTIONS.map((a) => ({{
        id: a.id,
        label: a.label,
        directAction: a.id,
        items: [],
      }}));
    }}
    if (arcId === "plugins") {{
      const list = [
        {{ id: "connections", label: "INTEGRAZIONI", directAction: "connections", items: [] }},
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
          label: "SYNC PLUGINS",
          items: ["Nessun plugin sincronizzato", "Apri Integrazioni o Plugins per configurare"],
        }});
      }}
      return list;
    }}
    if (arcId === "telemetry") {{
      return METRIC_ORDER.map((k) => ({{
        id: "tel_" + k,
        label: k + " · " + (st.metrics[k] ? st.metrics[k].text : "N/D"),
        items: [
          "Metrica: " + k,
          "Valore attuale: " + (st.metrics[k] ? st.metrics[k].text : "N/D"),
          "Utilizzo: " + Math.round((st.metrics[k] ? st.metrics[k].pct : 0)) + "%",
        ],
      }}));
    }}
    return [];
  }}

  function wrapLines(text, maxChars) {{
    const words = String(text || "").split(/\\s+/).filter(Boolean);
    const out = [];
    let cur = "";
    words.forEach((w) => {{
      if ((cur + " " + w).trim().length <= maxChars) {{
        cur = (cur + " " + w).trim();
      }} else {{
        if (cur) out.push(cur);
        cur = w;
      }}
    }});
    if (cur) out.push(cur);
    return out.slice(0, 3);
  }}

  function drawRoboticFrame() {{
    const w = st.width;
    const h = st.height;
    const baseMaxR = Math.min(w, h) * 0.44;

    ctx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);

    st.zoom += (st.targetZoom - st.zoom) * 0.18;
    const targetFit = st.activeSecIdx !== null ? 0.74 : st.openArc ? 0.86 : 1.0;
    st.autoFit += (targetFit - st.autoFit) * 0.16;
    const effScale = st.zoom * st.autoFit;
    st.arcAnim += ((st.openArc ? 1 : 0) - st.arcAnim) * 0.18;
    st.subAnim += ((st.activeSecIdx !== null ? 1 : 0) - st.subAnim) * 0.18;

    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, w, h);

    // Transform pointer screen coordinates into centered zoomed coordinates
    const originX = w * 0.5 + st.panX;
    const originY = h * 0.5 + st.panY;
    const wx = (st.mx - originX) / effScale;
    const wy = (st.my - originY) / effScale;
    const dist = Math.hypot(wx, wy);
    const mAng = Math.atan2(wy, wx);

    ctx.save();
    ctx.translate(originX, originY);
    ctx.scale(effScale, effScale);

    const rCore = baseMaxR * 0.22;
    const rP1In = baseMaxR * 0.255;
    const rP1Out = baseMaxR * 0.39;
    const rTelIn = baseMaxR * 0.415;
    const rTelOut = baseMaxR * 0.57;
    const rActInBase = baseMaxR * 0.60;
    const rActOutBase = baseMaxR * 0.715;

    const overCore = dist <= rCore;
    const overOuterBand = !st.openArc && dist >= rActInBase - 10 && dist <= rActOutBase + baseMaxR * 0.18;
    st.hoverCore += ((overCore ? 1 : 0) - st.hoverCore) * 0.18;
    st.hoverOuter += ((overOuterBand ? 1 : 0) - st.hoverOuter) * 0.16;

    // Steel-blue radial aura only under rings
    const halo = ctx.createRadialGradient(0, 0, rCore * 0.4, 0, 0, baseMaxR * 1.15);
    halo.addColorStop(0, "rgba(42, 120, 178, 0.20)");
    halo.addColorStop(0.65, "rgba(18, 56, 92, 0.08)");
    halo.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(0, 0, baseMaxR * 1.15, 0, Math.PI * 2);
    ctx.fill();

    st.hitRegions = [];
    let currentHover = null;

    // ── RING 3: Outer Quick-Action Ring (hover-expands when no main arc locked) ──
    const actExpand = st.hoverOuter * (baseMaxR * 0.14);
    const actIn = rActInBase + actExpand * 0.3;
    const actOut = rActOutBase + actExpand;
    const actStep = (Math.PI * 2) / ACTIONS.length;
    const actGap = 0.04;

    ACTIONS.forEach((act, idx) => {{
      const a0 = -Math.PI / 2 + idx * actStep + actGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * actStep - actGap * 0.5;
      const hit = !st.openArc && dist >= actIn - 4 && dist <= actOut + 8 && angleInArc(mAng, a0, a1);
      if (hit) currentHover = {{ kind: "action", id: act.id, label: act.label }};

      const pop = hit ? 7 : 0;
      const mid = drawSegmentedWedge(actIn, actOut + pop, a0, a1, {{
        hovered: hit,
        active: false,
      }});

      if (!st.openArc) {{
        st.hitRegions.push({{
          kind: "action",
          id: act.id,
          rIn: actIn - 4,
          rOut: actOut + 10,
          a0,
          a1,
        }});
      }}

      const rMid = (actIn + actOut + pop) * 0.5;
      if (st.hoverOuter > 0.16 && !st.openArc) {{
        ctx.save();
        ctx.globalAlpha = Math.min(1, st.hoverOuter * 1.25);
        const chordMax = Math.max(24, rMid * (a1 - a0) * 0.88);
        drawArcLabel(
          rMid,
          mid,
          act.short || act.label,
          hit ? "#ffffff" : "#bce6ff",
          hit ? "bold 9px Consolas, monospace" : "bold 8px Consolas, monospace",
          chordMax
        );
        ctx.restore();
      }} else {{
        ctx.fillStyle = "rgba(118, 198, 245, 0.55)";
        ctx.beginPath();
        ctx.arc(Math.cos(mid) * rMid, Math.sin(mid) * rMid, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }}
    }});

    // ── RING 2: 8-Segment Live Telemetry Ring (clickable -> opens telemetry arc) ──
    const telStep = (Math.PI * 2) / METRIC_ORDER.length;
    const telGap = 0.055;
    METRIC_ORDER.forEach((key, idx) => {{
      const a0 = -Math.PI / 2 + idx * telStep + telGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * telStep - telGap * 0.5;
      const hit = dist >= rTelIn && dist <= rTelOut && angleInArc(mAng, a0, a1);
      if (hit) currentHover = {{ kind: "telemetry", id: key, label: key }};

      const info = st.metrics[key] || {{ pct: 0, text: "N/D" }};
      const pct = Math.max(0, Math.min(100, Number(info.pct) || 0));
      const mid = drawSegmentedWedge(rTelIn, rTelOut, a0, a1, {{
        hovered: hit,
        active: st.openArc === "telemetry" && st.activeSecIdx === idx,
      }});

      st.hitRegions.push({{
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
        const barCol = pct > 90 ? "#ff4d6d" : pct > 70 ? "#ff9f43" : "#74ccff";
        ctx.strokeStyle = barCol;
        ctx.lineWidth = 3.0;
        ctx.beginPath();
        ctx.arc(0, 0, rTelIn + 4, a0 + 0.025, a0 + Math.max(0.025, span - 0.02));
        ctx.stroke();
      }}

      drawArcLabel(rTelIn + (rTelOut - rTelIn) * 0.64, mid, key, "#7ac2f0", "bold 8px Consolas, monospace");
      drawArcLabel(
        rTelIn + (rTelOut - rTelIn) * 0.34,
        mid,
        String(info.text || "N/D").slice(0, 7),
        "#e6f6ff",
        "bold 8px Consolas, monospace"
      );
    }});

    // ── RING 1: 3 Panel Robotic Segments (DATI, SISTEMA, PLUGINS & CONNECTIONS) ──
    const panStep = (Math.PI * 2) / PANELS.length;
    const panGap = 0.095;
    PANELS.forEach((p, idx) => {{
      const a0 = -Math.PI / 2 + idx * panStep + panGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * panStep - panGap * 0.5;
      const hit = dist >= rP1In && dist <= rP1Out && angleInArc(mAng, a0, a1);
      const active = st.openArc === p.id;
      if (hit) currentHover = {{ kind: "panel", id: p.id, label: p.label }};

      const mid = drawSegmentedWedge(rP1In, rP1Out + (hit || active ? 3 : 0), a0, a1, {{
        hovered: hit,
        active,
      }});

      st.hitRegions.push({{
        kind: "panel",
        id: p.id,
        rIn: rP1In,
        rOut: rP1Out + 4,
        a0,
        a1,
      }});

      const label = p.id === "plugins" ? "PLUGINS & CONN." : p.label;
      drawArcLabel(
        (rP1In + rP1Out) * 0.5,
        mid,
        label,
        active || hit ? "#ffffff" : "#b0e0ff",
        "bold 9px Consolas, monospace"
      );
    }});

    // ── EXPANDED CLICKED ARC MENU: Sections (Level 1) + Sub-Sections (Level 2) ──
    if (st.openArc && st.arcAnim > 0.05) {{
      const sections = buildArcSections(st.openArc);
      if (sections.length > 0) {{
        const rFanIn = baseMaxR * (0.74 + 0.02 * st.arcAnim);
        const rFanOut = baseMaxR * (0.74 + 0.23 * st.arcAnim);
        const fanSpan = Math.PI * 1.72;
        const fanStart = -Math.PI / 2 - fanSpan * 0.5;
        const step = fanSpan / sections.length;
        const gap = Math.min(0.05, step * 0.14);

        // Glowing metallic guide rail connecting open sections
        ctx.strokeStyle = "rgba(102, 184, 232, 0.55)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(0, 0, rFanIn - 4, fanStart, fanStart + fanSpan);
        ctx.stroke();

        sections.forEach((sec, idx) => {{
          const a0 = fanStart + idx * step + gap * 0.5;
          const a1 = fanStart + (idx + 1) * step - gap * 0.5;
          const isAct = st.activeSecIdx === idx;
          const hit = dist >= rFanIn - 4 && dist <= rFanOut + 8 && angleInArc(mAng, a0, a1);
          if (hit) currentHover = {{ kind: "arc_sec", id: sec.id, index: idx, label: sec.label }};

          const mid = drawSegmentedWedge(rFanIn, rFanOut + (hit || isAct ? 6 : 0), a0, a1, {{
            hovered: hit,
            active: isAct,
          }});

          st.hitRegions.push({{
            kind: "arc_sec",
            id: sec.id,
            index: idx,
            section: sec,
            rIn: rFanIn - 4,
            rOut: rFanOut + 10,
            a0,
            a1,
          }});

          // Point node on the inner rail
          const px = Math.cos(mid) * (rFanIn - 4);
          const py = Math.sin(mid) * (rFanIn - 4);
          ctx.fillStyle = isAct || hit ? "#ffffff" : "#74ccff";
          ctx.beginPath();
          ctx.arc(px, py, isAct || hit ? 4.2 : 3.0, 0, Math.PI * 2);
          ctx.fill();

          const shortLbl = sec.label.length > 15 ? sec.label.slice(0, 14) + "…" : sec.label;
          const rFanMid = (rFanIn + rFanOut) * 0.5;
          drawArcLabel(
            rFanMid,
            mid,
            shortLbl,
            hit || isAct ? "#ffffff" : "#cdeeff",
            "bold 8.5px Consolas, monospace",
            Math.max(26, rFanMid * (a1 - a0) * 0.88)
          );
        }});

        // Level-2 sub-section arc when a section point is clicked
        if (st.activeSecIdx !== null && sections[st.activeSecIdx]) {{
          const activeSec = sections[st.activeSecIdx];
          const subItems = Array.isArray(activeSec.items) ? activeSec.items : [];
          if (subItems.length > 0 && st.subAnim > 0.05) {{
            const rSubIn = baseMaxR * 1.01;
            const rSubOut = baseMaxR * (1.01 + 0.19 * st.subAnim);
            const subSpan = Math.min(Math.PI * 1.85, Math.max(Math.PI * 0.75, subItems.length * 0.24));
            const subStart = -Math.PI / 2 - subSpan * 0.5;
            const subStep = subSpan / subItems.length;
            const subGap = Math.min(0.04, subStep * 0.14);

            // Outer rail for Level-2 sub-points
            ctx.strokeStyle = "rgba(166, 220, 255, 0.45)";
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.arc(0, 0, rSubIn - 3, subStart, subStart + subSpan);
            ctx.stroke();

            subItems.forEach((rawItem, sIdx) => {{
              const itemText = typeof rawItem === "string" ? rawItem : String(rawItem);
              const sa0 = subStart + sIdx * subStep + subGap * 0.5;
              const sa1 = subStart + (sIdx + 1) * subStep - subGap * 0.5;
              const sAct = st.activeSubIdx === sIdx;
              const sHit = dist >= rSubIn - 4 && dist <= rSubOut + 8 && angleInArc(mAng, sa0, sa1);
              if (sHit) currentHover = {{ kind: "arc_sub", index: sIdx, label: itemText }};

              const sMid = drawSegmentedWedge(rSubIn, rSubOut + (sHit || sAct ? 5 : 0), sa0, sa1, {{
                hovered: sHit,
                active: sAct,
              }});

              st.hitRegions.push({{
                kind: "arc_sub",
                index: sIdx,
                text: itemText,
                isModules: Boolean(activeSec.isModules),
                rIn: rSubIn - 4,
                rOut: rSubOut + 8,
                a0: sa0,
                a1: sa1,
              }});

              // Sub-point dot
              ctx.fillStyle = sAct || sHit ? "#ffffff" : "#66b8e8";
              ctx.beginPath();
              ctx.arc(Math.cos(sMid) * (rSubIn - 3), Math.sin(sMid) * (rSubIn - 3), 2.8, 0, Math.PI * 2);
              ctx.fill();

              const shortItem = itemText.length > 16 ? itemText.slice(0, 15) + "…" : itemText;
              const rSubMid = (rSubIn + rSubOut) * 0.5;
              drawArcLabel(
                rSubMid,
                sMid,
                shortItem,
                sAct || sHit ? "#ffffff" : "#bce6ff",
                "bold 8px Consolas, monospace",
                Math.max(24, rSubMid * (sa1 - sa0) * 0.88)
              );
            }});
          }}
        }}
      }}
    }}

    // ── CENTER CIRCLE: Robotic metallic core + Live Clock + Hover "JARVIS" ──
    ctx.save();
    ctx.rotate(st.t * 0.42);
    ctx.strokeStyle = "#4fa2d8";
    ctx.lineWidth = 2.0;
    ctx.setLineDash([16, 8, 5, 8]);
    ctx.beginPath();
    ctx.arc(0, 0, rCore + 4, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    const tickCount = 30;
    for (let i = 0; i < tickCount; i++) {{
      const a = (i / tickCount) * Math.PI * 2 - st.t * 0.25;
      const wave = 0.35 + 0.65 * Math.abs(Math.sin(i * 0.8 + st.t * 4.5));
      const len = 3 + wave * st.amp * 8;
      ctx.strokeStyle = i % 2 === 0 ? "rgba(115, 200, 248, 0.85)" : "rgba(54, 130, 186, 0.65)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * (rCore - len - 3), Math.sin(a) * (rCore - len - 3));
      ctx.lineTo(Math.cos(a) * (rCore - 3), Math.sin(a) * (rCore - 3));
      ctx.stroke();
    }}

    const coreGrad = ctx.createRadialGradient(0, -rCore * 0.25, 3, 0, 0, rCore);
    coreGrad.addColorStop(0, st.hoverCore > 0.2 ? "#153d60" : "#0b2238");
    coreGrad.addColorStop(0.75, "#051220");
    coreGrad.addColorStop(1, "#020810");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(0, 0, rCore, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = st.hoverCore > 0.2 ? "#a6e8ff" : "#3a86b7";
    ctx.lineWidth = 2.2;
    ctx.stroke();

    st.hitRegions.push({{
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
      const lift = st.hoverCore * Math.min(13, rCore * 0.24);
      ctx.fillStyle = "#d4f4ff";
      ctx.font = "bold " + Math.max(12, Math.round(rCore * 0.28)) + "px Consolas, monospace";
      ctx.fillText("JARVIS", 0, -lift * 0.95);
      ctx.restore();

      const drop = st.hoverCore * Math.min(12, rCore * 0.22);
      ctx.fillStyle = "#7cc8f5";
      ctx.font = "bold " + Math.max(10, Math.round(rCore * 0.21)) + "px Consolas, monospace";
      ctx.fillText(clockStr, 0, drop);
    }} else {{
      ctx.fillStyle = "#c0e9ff";
      ctx.font = "bold " + Math.max(12, Math.round(rCore * 0.26)) + "px Consolas, monospace";
      ctx.fillText(clockStr, 0, 0);
    }}

    ctx.restore();

    // Detail banner at bottom-center of canvas when hovering or selecting a sub-point
    const bannerText = (currentHover && currentHover.label) || st.detailText;
    if (bannerText) {{
      const lines = wrapLines(bannerText, 78);
      const bh = 16 + lines.length * 14;
      const bw = Math.min(w - 32, 620);
      const bx = (w - bw) * 0.5;
      const by = h - bh - 8;
      ctx.save();
      ctx.fillStyle = "rgba(4, 14, 24, 0.90)";
      ctx.strokeStyle = "#3a86b7";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.roundRect(bx, by, bw, bh, 5);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#d4f2ff";
      ctx.font = "bold 11px Consolas, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      lines.forEach((ln, li) => {{
        ctx.fillText(ln, w * 0.5, by + 15 + li * 14);
      }});
      ctx.restore();
    }}

    st.hoverTarget = currentHover;
    canvas.style.cursor = currentHover ? "pointer" : overCore ? "pointer" : "grab";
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
    const effScale = st.zoom * st.autoFit;
    const wx = (sx - (st.width * 0.5 + st.panX)) / effScale;
    const wy = (sy - (st.height * 0.5 + st.panY)) / effScale;
    const dist = Math.hypot(wx, wy);
    const ang = Math.atan2(wy, wx);

    for (let i = st.hitRegions.length - 1; i >= 0; i--) {{
      const reg = st.hitRegions[i];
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
            st.activeSecIdx = null;
            st.activeSubIdx = null;
            st.detailText = reg.id.toUpperCase() + " · Seleziona un punto dall'arco";
          }}
          return;
        }}
        if (reg.kind === "telemetry") {{
          st.openArc = "telemetry";
          st.activeSecIdx = reg.index;
          st.activeSubIdx = null;
          const info = st.metrics[reg.id] || {{ text: "N/D" }};
          st.detailText = reg.id + ": " + info.text;
          return;
        }}
        if (reg.kind === "arc_sec") {{
          const sec = reg.section;
          if (sec && sec.directAction === "export_json") {{
            st.detailText = "Esportazione JSON in corso...";
            emit({{ type: "export_json" }});
            return;
          }}
          if (sec && sec.directAction) {{
            st.detailText = sec.label;
            emit({{ type: "system_action", action: sec.directAction }});
            return;
          }}
          if (st.activeSecIdx === reg.index) {{
            st.activeSecIdx = null;
            st.activeSubIdx = null;
          }} else {{
            st.activeSecIdx = reg.index;
            st.activeSubIdx = null;
            st.detailText = sec ? sec.label + " (" + (sec.items ? sec.items.length : 0) + " voci)" : "";
          }}
          return;
        }}
        if (reg.kind === "arc_sub") {{
          st.activeSubIdx = reg.index;
          st.detailText = reg.text;
          if (reg.isModules && MODULES[reg.index]) {{
            const mod = MODULES[reg.index];
            st.detailText = "#" + mod.rk + " " + mod.nm + " — " + mod.d;
            emit({{ type: "pick", id: mod.id }});
          }}
          return;
        }}
        if (reg.kind === "action") {{
          st.detailText = reg.id.toUpperCase();
          emit({{ type: "system_action", action: reg.id }});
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
    const wx = (sx - (st.width * 0.5 + st.panX)) / effScale;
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
      st.openArc = panelId ? String(panelId) : null;
      st.activeSecIdx = null;
      st.activeSubIdx = null;
    }},
    openRing(ringId, section, subIndex) {{
      const key = String(ringId || "").trim().toLowerCase();
      if (!key || key === "close" || key === "none") {{
        st.openArc = null;
        st.activeSecIdx = null;
        st.activeSubIdx = null;
        st.detailText = "";
        return;
      }}
      st.openArc = key;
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
        st.detailText = key.toUpperCase() + " · Seleziona un punto dall'arco";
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
            self._on_message(payload)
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
