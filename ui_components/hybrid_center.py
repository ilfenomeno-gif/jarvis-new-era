"""Self-contained HTML5 Robotic Metallic-Blue Rings center stage for NativeJarvisHud."""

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
) -> str:
    """Build the pure-black + metallic-blue segmented robotic rings HTML5 Canvas stage."""
    safe_modules = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    safe_deps = json.dumps(dependencies, ensure_ascii=False).replace("</", "<\\/")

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
  #stateBadge {{
    position: fixed;
    top: 8px;
    right: 10px;
    padding: 4px 10px;
    border-radius: 4px;
    border: 1px solid rgba(94, 168, 220, 0.45);
    background: rgba(5, 13, 22, 0.85);
    font-size: 11px;
    letter-spacing: 0.1em;
    color: #79c4f2;
    pointer-events: none;
  }}
  #hintBadge {{
    position: fixed;
    top: 8px;
    left: 10px;
    padding: 4px 10px;
    border-radius: 4px;
    border: 1px solid rgba(58, 134, 183, 0.35);
    background: rgba(5, 13, 22, 0.82);
    font-size: 10px;
    letter-spacing: 0.05em;
    color: #6a96b5;
    pointer-events: none;
  }}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<div id="hintBadge">CORONA ESTERNA: PASSA IL CURSORE PER APRIRE I COMANDI · CENTRO: ORA / JARVIS</div>
<div id="stateBadge">STATO · IDLE</div>
<script>
(() => {{
  const MODULES = {safe_modules};
  const DEPS = {safe_deps};
  const BY_ID = Object.create(null);
  MODULES.forEach((m) => {{ BY_ID[m.id] = m; }});

  const PANELS = [
    {{ id: "dati", label: "DATI" }},
    {{ id: "sistema", label: "SISTEMA" }},
    {{ id: "plugins", label: "PLUGINS & CONNECTIONS" }},
  ];

  const ACTIONS = [
    {{ id: "remote", label: "REMOTE CONTROL" }},
    {{ id: "fullscreen", label: "FULLSCREEN" }},
    {{ id: "desktop_shortcut", label: "CREATE DESKTOP SHORTCUT" }},
    {{ id: "autostart", label: "AUTO-START: OFF" }},
    {{ id: "customize", label: "CUSTOMISE ASSISTANT" }},
    {{ id: "audio", label: "AUDIO DEVICES" }},
    {{ id: "memory", label: "MEMORY" }},
    {{ id: "plugins", label: "PLUGINS" }},
    {{ id: "dictation", label: "OFFLINE DICTATION" }},
    {{ id: "gev", label: "GOD'S EYE VIEW" }},
    {{ id: "whiteboard", label: "LAVAGNA" }},
    {{ id: "toggle_2d_safe", label: "2D SAFE" }},
  ];

  const METRIC_ORDER = ["CPU", "MEM", "NET", "GPU", "TMP", "UP", "PROC", "OS"];

  const canvas = document.getElementById("stage");
  const ctx = canvas.getContext("2d", {{ alpha: false }});
  const stateBadge = document.getElementById("stateBadge");

  const st = {{
    width: 900,
    height: 600,
    dpr: 1,
    t: 0,
    paused: false,
    amp: 0.25,
    sysState: "IDLE",
    selectedId: "core",
    viewId: null,
    activePanel: null,
    mx: -9999,
    my: -9999,
    hoverCore: 0,
    hoverOuter: 0,
    hoverTarget: null, // {{ kind, id, index }}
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
    st.width = Math.max(240, window.innerWidth || canvas.clientWidth || 900);
    st.height = Math.max(220, window.innerHeight || canvas.clientHeight || 600);
    canvas.width = Math.floor(st.width * st.dpr);
    canvas.height = Math.floor(st.height * st.dpr);
    ctx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);
  }}
  window.addEventListener("resize", resize);
  resize();

  function normAngle(a) {{
    const twoPi = Math.PI * 2;
    let res = a % twoPi;
    if (res < 0) res += twoPi;
    return res;
  }}

  function angleInArc(ang, start, end) {{
    const a = normAngle(ang);
    const s = normAngle(start);
    const e = normAngle(end);
    if (s <= e) return a >= s && a <= e;
    return a >= s || a <= e;
  }}

  function drawSegmentedWedge(cx, cy, rIn, rOut, a0, a1, opts) {{
    const mid = (a0 + a1) * 0.5;
    const isHov = Boolean(opts.hovered);
    const isAct = Boolean(opts.active);

    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, rOut, a0, a1);
    ctx.arc(cx, cy, rIn, a1, a0, true);
    ctx.closePath();

    // Steel-blue metallic radial gradient
    const g = ctx.createRadialGradient(cx, cy, rIn, cx, cy, rOut);
    if (isHov || isAct) {{
      g.addColorStop(0, "rgba(28, 86, 134, 0.92)");
      g.addColorStop(0.55, "rgba(54, 132, 192, 0.95)");
      g.addColorStop(1, "rgba(18, 52, 84, 0.92)");
    }} else {{
      g.addColorStop(0, "rgba(10, 26, 44, 0.92)");
      g.addColorStop(0.55, "rgba(24, 62, 96, 0.90)");
      g.addColorStop(1, "rgba(8, 22, 36, 0.94)");
    }}
    ctx.fillStyle = g;
    ctx.fill();

    // Robotic metallic bevel border
    ctx.strokeStyle = isAct ? "#8fe3ff" : isHov ? "#a8e6ff" : "#3a86b7";
    ctx.lineWidth = isAct || isHov ? 2.0 : 1.25;
    ctx.stroke();

    // Specular metallic highlight arc near outer edge
    ctx.strokeStyle = isHov || isAct ? "rgba(186, 238, 255, 0.72)" : "rgba(112, 184, 232, 0.36)";
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.arc(cx, cy, rOut - 2.5, a0 + 0.02, a1 - 0.02);
    ctx.stroke();

    // Optional inner robotic notch lines at segment ends
    const notchLen = Math.min(6, (rOut - rIn) * 0.25);
    ctx.strokeStyle = "#66b8e8";
    ctx.lineWidth = 1.2;
    [a0 + 0.015, a1 - 0.015].forEach((edge) => {{
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(edge) * (rIn + 2), cy + Math.sin(edge) * (rIn + 2));
      ctx.lineTo(cx + Math.cos(edge) * (rIn + notchLen), cy + Math.sin(edge) * (rIn + notchLen));
      ctx.stroke();
    }});

    ctx.restore();
    return mid;
  }}

  function drawArcLabel(cx, cy, r, mid, text, color, fontSpec) {{
    ctx.save();
    ctx.translate(cx + Math.cos(mid) * r, cy + Math.sin(mid) * r);
    let rot = mid + Math.PI * 0.5;
    // Keep text upright on lower semicircle
    const deg = normAngle(mid);
    if (deg > 0.15 && deg < Math.PI - 0.15) {{
      rot -= Math.PI;
    }}
    ctx.rotate(rot);
    ctx.fillStyle = color;
    ctx.font = fontSpec;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, 0, 0);
    ctx.restore();
  }}

  function drawRoboticFrame() {{
    const w = st.width;
    const h = st.height;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const maxR = Math.min(w, h) * 0.46;

    // Pure black background
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, w, h);

    // Subtle steel-blue ambient halo right behind rings only
    const halo = ctx.createRadialGradient(cx, cy, maxR * 0.15, cx, cy, maxR * 1.06);
    halo.addColorStop(0, "rgba(38, 108, 162, 0.18)");
    halo.addColorStop(0.65, "rgba(18, 56, 90, 0.09)");
    halo.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(cx, cy, maxR * 1.06, 0, Math.PI * 2);
    ctx.fill();

    // Distances from mouse for hover logic
    const dx = st.mx - cx;
    const dy = st.my - cy;
    const dist = Math.hypot(dx, dy);
    const mAng = Math.atan2(dy, dx);

    const rCore = maxR * 0.27;
    const rP1In = maxR * 0.305;
    const rP1Out = maxR * 0.455;
    const rTelIn = maxR * 0.485;
    const rTelOut = maxR * 0.675;
    const rActInBase = maxR * 0.71;
    const rActOutBase = maxR * 0.84;

    const overCore = dist <= rCore;
    const overOuterBand = dist >= rActInBase - 12 && dist <= maxR * 1.08;
    st.hoverCore += ((overCore ? 1 : 0) - st.hoverCore) * 0.18;
    st.hoverOuter += ((overOuterBand ? 1 : 0) - st.hoverOuter) * 0.16;

    st.hitRegions = [];
    let currentHover = null;

    // ── OUTER ROBOTIC RING: 12 System Action Petals (expands on hover) ───────
    const actExpand = st.hoverOuter * (maxR * 0.13);
    const actIn = rActInBase + actExpand * 0.35;
    const actOut = rActOutBase + actExpand;
    const actStep = (Math.PI * 2) / ACTIONS.length;
    const actGap = 0.042;
    const actRot = Math.sin(st.t * 0.25) * 0.015;

    ACTIONS.forEach((act, idx) => {{
      const a0 = -Math.PI / 2 + idx * actStep + actGap * 0.5 + actRot;
      const a1 = -Math.PI / 2 + (idx + 1) * actStep - actGap * 0.5 + actRot;
      const hit = dist >= actIn - 4 && dist <= actOut + 6 && angleInArc(mAng, a0, a1);
      if (hit) currentHover = {{ kind: "action", id: act.id, index: idx }};

      const pop = hit ? 7 : 0;
      const mid = drawSegmentedWedge(cx, cy, actIn, actOut + pop, a0, a1, {{
        hovered: hit,
        active: act.id === "toggle_2d_safe" && false,
      }});

      st.hitRegions.push({{
        kind: "action",
        id: act.id,
        rIn: actIn - 4,
        rOut: actOut + 10,
        a0,
        a1,
      }});

      // Show crisp short/full label: subtle ticks at rest, full text as outer ring opens
      const rMid = (actIn + actOut + pop) * 0.5;
      if (st.hoverOuter > 0.18 || hit) {{
        ctx.save();
        ctx.globalAlpha = Math.min(1, st.hoverOuter * 1.25 + (hit ? 0.5 : 0));
        const txt = act.label.length > 15 ? act.label.slice(0, 14) + "…" : act.label;
        drawArcLabel(
          cx,
          cy,
          rMid,
          mid,
          hit ? act.label : txt,
          hit ? "#ffffff" : "#bfe6ff",
          hit ? "bold 9px Consolas, monospace" : "bold 8px Consolas, monospace"
        );
        ctx.restore();
      }} else {{
        // Robotic mechanical pips along closed outer ring
        ctx.fillStyle = "rgba(118, 198, 245, 0.55)";
        ctx.beginPath();
        ctx.arc(cx + Math.cos(mid) * rMid, cy + Math.sin(mid) * rMid, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }}
    }});

    // Hover callout pill for outer action ring so long names like CREATE DESKTOP SHORTCUT are 100% legible
    if (currentHover && currentHover.kind === "action") {{
      const found = ACTIONS.find((a) => a.id === currentHover.id);
      if (found) {{
        const label = found.label;
        ctx.save();
        ctx.font = "bold 11px Consolas, monospace";
        const tw = ctx.measureText(label).width + 22;
        const bx = cx - tw * 0.5;
        const by = cy - maxR * 0.99;
        ctx.fillStyle = "rgba(8, 24, 40, 0.94)";
        ctx.strokeStyle = "#79c8f5";
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.roundRect(bx, by, tw, 22, 4);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#e4f6ff";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(label, cx, by + 11);
        ctx.restore();
      }}
    }}

    // ── RING 2: Telemetry Robotic Ring (CPU, MEM, NET, GPU, TMP, UP, PROC, OS) ─
    const telStep = (Math.PI * 2) / METRIC_ORDER.length;
    const telGap = 0.055;
    METRIC_ORDER.forEach((key, idx) => {{
      const a0 = -Math.PI / 2 + idx * telStep + telGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * telStep - telGap * 0.5;
      const hit = dist >= rTelIn && dist <= rTelOut && angleInArc(mAng, a0, a1);
      if (hit) currentHover = {{ kind: "metric", id: key, index: idx }};

      const info = st.metrics[key] || {{ pct: 0, text: "N/D" }};
      const pct = Math.max(0, Math.min(100, Number(info.pct) || 0));
      const mid = drawSegmentedWedge(cx, cy, rTelIn, rTelOut, a0, a1, {{
        hovered: hit,
        active: false,
      }});

      // Proportional metallic gauge bar inside the segment
      const span = (a1 - a0) * (pct / 100);
      if (pct > 0) {{
        const barCol = pct > 90 ? "#ff4d6d" : pct > 70 ? "#ff9f43" : "#66c7ff";
        ctx.strokeStyle = barCol;
        ctx.lineWidth = 3.2;
        ctx.beginPath();
        ctx.arc(cx, cy, rTelIn + 5, a0 + 0.03, a0 + Math.max(0.03, span - 0.02));
        ctx.stroke();
      }}

      drawArcLabel(
        cx,
        cy,
        rTelIn + (rTelOut - rTelIn) * 0.62,
        mid,
        key,
        "#78bce8",
        "bold 9px Consolas, monospace"
      );
      drawArcLabel(
        cx,
        cy,
        rTelIn + (rTelOut - rTelIn) * 0.34,
        mid,
        String(info.text || "N/D").slice(0, 7),
        "#e2f5ff",
        "bold 9px Consolas, monospace"
      );
    }});

    // ── RING 1: 3 Cut Robotic Panel Arcs (DATI, SISTEMA, PLUGINS & CONNECTIONS) ─
    const panStep = (Math.PI * 2) / PANELS.length;
    const panGap = 0.095;
    PANELS.forEach((p, idx) => {{
      const a0 = -Math.PI / 2 + idx * panStep + panGap * 0.5;
      const a1 = -Math.PI / 2 + (idx + 1) * panStep - panGap * 0.5;
      const hit = dist >= rP1In && dist <= rP1Out && angleInArc(mAng, a0, a1);
      const active = st.activePanel === p.id;
      if (hit) currentHover = {{ kind: "panel", id: p.id, index: idx }};

      const mid = drawSegmentedWedge(
        cx,
        cy,
        rP1In,
        rP1Out + (hit || active ? 3 : 0),
        a0,
        a1,
        {{ hovered: hit, active }}
      );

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
        cx,
        cy,
        (rP1In + rP1Out) * 0.5,
        mid,
        label,
        active || hit ? "#ffffff" : "#a8defc",
        "bold 10px Consolas, monospace"
      );
    }});

    // ── CENTER CIRCLE: Robotic metallic core + Live Clock + Hover "JARVIS" ──
    // Rotating robotic cut ring framing the core
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(st.t * 0.45);
    ctx.strokeStyle = "#4fa2d8";
    ctx.lineWidth = 2.0;
    ctx.setLineDash([18, 9, 6, 9]);
    ctx.beginPath();
    ctx.arc(0, 0, rCore + 4, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // Audio-reactive metallic ticks inside rim
    const tickCount = 32;
    for (let i = 0; i < tickCount; i++) {{
      const a = (i / tickCount) * Math.PI * 2 - st.t * 0.25;
      const wave = 0.35 + 0.65 * Math.abs(Math.sin(i * 0.8 + st.t * 4.5));
      const len = 3 + wave * st.amp * 10;
      ctx.strokeStyle = i % 2 === 0 ? "rgba(115, 200, 248, 0.85)" : "rgba(54, 130, 186, 0.65)";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * (rCore - len - 3), cy + Math.sin(a) * (rCore - len - 3));
      ctx.lineTo(cx + Math.cos(a) * (rCore - 3), cy + Math.sin(a) * (rCore - 3));
      ctx.stroke();
    }}

    // Core disc gradient
    const coreGrad = ctx.createRadialGradient(cx, cy - rCore * 0.25, 4, cx, cy, rCore);
    coreGrad.addColorStop(0, st.hoverCore > 0.2 ? "#143757" : "#0b2238");
    coreGrad.addColorStop(0.75, "#051220");
    coreGrad.addColorStop(1, "#020810");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, rCore, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = st.hoverCore > 0.2 ? "#8fe3ff" : "#3a86b7";
    ctx.lineWidth = 2.2;
    ctx.stroke();

    // Inner robotic corner arcs
    for (let q = 0; q < 4; q++) {{
      const qa = q * (Math.PI * 0.5) + st.t * 0.15;
      ctx.strokeStyle = "rgba(140, 220, 255, 0.65)";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.arc(cx, cy, rCore - 8, qa - 0.26, qa + 0.26);
      ctx.stroke();
    }}

    // Live clock string
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const ss = String(now.getSeconds()).padStart(2, "0");
    const clockStr = hh + ":" + mm + ":" + ss;

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    if (st.hoverCore > 0.08) {{
      // Reveal "JARVIS" cleanly above the live clock when hovered
      ctx.save();
      ctx.globalAlpha = Math.min(1, st.hoverCore * 1.4);
      const lift = st.hoverCore * Math.min(14, rCore * 0.22);
      ctx.fillStyle = "#c8f0ff";
      ctx.font = "bold " + Math.max(13, Math.round(rCore * 0.27)) + "px Consolas, monospace";
      ctx.fillText("JARVIS", cx, cy - lift * 0.95);
      ctx.restore();

      const drop = st.hoverCore * Math.min(13, rCore * 0.20);
      ctx.fillStyle = "#7cc8f5";
      ctx.font = "bold " + Math.max(11, Math.round(rCore * 0.20)) + "px Consolas, monospace";
      ctx.fillText(clockStr, cx, cy + drop);
    }} else {{
      // At rest: center circle shows the time crisp and centered
      ctx.fillStyle = "#b8e6ff";
      ctx.font = "bold " + Math.max(13, Math.round(rCore * 0.25)) + "px Consolas, monospace";
      ctx.fillText(clockStr, cx, cy);
    }}

    st.hoverTarget = currentHover;
    canvas.style.cursor = currentHover ? "pointer" : overCore ? "crosshair" : "default";
  }}

  canvas.addEventListener("pointermove", (e) => {{
    const rect = canvas.getBoundingClientRect();
    st.mx = e.clientX - rect.left;
    st.my = e.clientY - rect.top;
  }});
  canvas.addEventListener("pointerleave", () => {{
    st.mx = -9999;
    st.my = -9999;
  }});
  canvas.addEventListener("click", (e) => {{
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const cx = st.width * 0.5;
    const cy = st.height * 0.5;
    const dist = Math.hypot(x - cx, y - cy);
    const ang = Math.atan2(y - cy, x - cx);

    for (let i = st.hitRegions.length - 1; i >= 0; i--) {{
      const reg = st.hitRegions[i];
      if (dist >= reg.rIn && dist <= reg.rOut && angleInArc(ang, reg.a0, reg.a1)) {{
        if (reg.kind === "panel") {{
          st.activePanel = st.activePanel === reg.id ? null : reg.id;
          emit({{ type: "open_panel", panel: reg.id }});
          return;
        }}
        if (reg.kind === "action") {{
          emit({{ type: "system_action", action: reg.id }});
          return;
        }}
      }}
    }}
  }});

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
    triggerPulse(_srcId, _dstId) {{
      // Preserved for scenario compatibility
    }},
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
    setActivePanel(panelId) {{
      st.activePanel = panelId ? String(panelId) : null;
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
    """HTML5 Canvas holographic center stage hosted inside NativeJarvisHud."""

    _js_dispatch_sig = pyqtSignal(str, tuple)

    def __init__(
        self,
        modules: list[dict[str, Any]],
        dependencies: dict[str, list[str]],
        *,
        on_message: Callable[[dict[str, Any]], None],
        on_fatal_fallback: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules
        self._dependencies = dependencies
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
        html = build_hybrid_center_html(self._modules, self._dependencies)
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

    def set_active_panel(self, panel: str | None) -> None:
        self._call_js("setActivePanel", panel)

    def set_paused(self, paused: bool) -> None:
        self._call_js("setPaused", bool(paused))

    def shutdown(self) -> None:
        self._shutdown = True
        self._pending_calls.clear()
