"""Self-contained HTML5 holographic orbital stage embedded as center widget in NativeJarvisHud."""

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
    """Build a standalone, offline-safe HTML5 Canvas holographic center page."""
    safe_modules = json.dumps(modules, ensure_ascii=False).replace("</", "<\\/")
    safe_deps = json.dumps(dependencies, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JARVIS Hybrid Center</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #00060a;
    color: #8ffcff;
    font-family: "Segoe UI", "Consolas", monospace;
    user-select: none;
  }}
  canvas#stage {{
    display: block;
    width: 100%;
    height: 100%;
    cursor: grab;
    touch-action: none;
  }}
  canvas#stage.dragging {{
    cursor: grabbing;
  }}
  #hudBadge {{
    position: fixed;
    top: 10px;
    left: 12px;
    padding: 5px 10px;
    border-radius: 5px;
    border: 1px solid rgba(0, 212, 255, 0.35);
    background: rgba(1, 13, 20, 0.78);
    font-size: 11px;
    letter-spacing: 0.08em;
    color: #00d4ff;
    pointer-events: none;
  }}
  #hudBadge span {{
    color: #7aa5b6;
    letter-spacing: 0.02em;
    margin-left: 8px;
  }}
  #statePill {{
    position: fixed;
    top: 10px;
    right: 12px;
    padding: 5px 10px;
    border-radius: 5px;
    border: 1px solid rgba(255, 107, 0, 0.38);
    background: rgba(1, 13, 20, 0.78);
    font-size: 11px;
    letter-spacing: 0.08em;
    color: #ff6b00;
    pointer-events: none;
  }}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<div id="hudBadge">HOLO 3D · HTML5<span>Trascina: ruota · Rotella: zoom · Doppio click: apri sistema</span></div>
<div id="statePill">STATO · IDLE</div>
<script>
(() => {{
  const MODULES = {safe_modules};
  const DEPS = {safe_deps};
  const BY_ID = Object.create(null);
  MODULES.forEach((m) => {{ BY_ID[m.id] = m; }});

  const canvas = document.getElementById("stage");
  const ctx = canvas.getContext("2d", {{ alpha: false }});
  const statePill = document.getElementById("statePill");

  const st = {{
    selectedId: "core",
    viewId: null,
    topView: false,
    paused: false,
    yaw: 0.58,
    pitch: 0.42,
    targetPitch: 0.42,
    zoom: 1.0,
    amp: 0.25,
    sysState: "IDLE",
    cpu: 0,
    ram: 0,
    gpu: 0,
    hoverId: null,
    hoverSub: null,
    pulse: null,
    t: 0,
    width: 800,
    height: 600,
    dpr: 1,
    hitTargets: [],
  }};

  const STARS = Array.from({{ length: 90 }}, (_, i) => ({{
    x: ((i * 73) % 997) / 997,
    y: ((i * 191) % 991) / 991,
    r: 0.6 + ((i * 37) % 10) / 7,
    a: 0.16 + ((i * 53) % 10) / 16,
    sp: 0.5 + ((i * 29) % 10) / 10,
  }}));

  function emit(payload) {{
    try {{
      console.log("{HYBRID_MSG_PREFIX}" + JSON.stringify(payload));
    }} catch (_e) {{
      // Ignore logging errors when host closes
    }}
  }}

  function resize() {{
    st.dpr = Math.min(window.devicePixelRatio || 1, 2);
    st.width = Math.max(200, window.innerWidth || canvas.clientWidth || 800);
    st.height = Math.max(200, window.innerHeight || canvas.clientHeight || 600);
    canvas.width = Math.floor(st.width * st.dpr);
    canvas.height = Math.floor(st.height * st.dpr);
    ctx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);
  }}
  window.addEventListener("resize", resize);
  resize();

  function stateColors() {{
    const key = String(st.sysState || "IDLE").toUpperCase();
    if (key.includes("THINK")) return {{ main: "#ff6b00", glow: "rgba(255, 107, 0, 0.34)" }};
    if (key.includes("LISTEN")) return {{ main: "#34d399", glow: "rgba(52, 211, 153, 0.32)" }};
    if (key.includes("SPEAK")) return {{ main: "#7af3ff", glow: "rgba(122, 243, 255, 0.38)" }};
    return {{ main: "#00d4ff", glow: "rgba(0, 212, 255, 0.32)" }};
  }}

  function hexToRgba(hex, alpha) {{
    const clean = String(hex || "#00d4ff").replace("#", "");
    if (clean.length !== 6) return "rgba(0,212,255," + alpha + ")";
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }}

  function drawArcReactor(cx, cy, rCore, palette) {{
    const pulse = 1 + Math.sin(st.t * 3.1) * 0.04 + st.amp * 0.14;
    const aura = ctx.createRadialGradient(cx, cy, 4, cx, cy, rCore * 3.0);
    aura.addColorStop(0, palette.glow);
    aura.addColorStop(0.55, hexToRgba(palette.main, 0.10));
    aura.addColorStop(1, "rgba(0, 6, 10, 0)");
    ctx.fillStyle = aura;
    ctx.beginPath();
    ctx.arc(cx, cy, rCore * 3.0, 0, Math.PI * 2);
    ctx.fill();

    // Audio-reactive radial equalizer bars
    const bars = 36;
    ctx.strokeStyle = hexToRgba(palette.main, 0.72);
    ctx.lineWidth = 2;
    for (let i = 0; i < bars; i++) {{
      const a = (i / bars) * Math.PI * 2 + st.t * 0.45;
      const wave = 0.35 + 0.65 * Math.abs(Math.sin(i * 0.7 + st.t * 4.2));
      const len = 4 + wave * st.amp * 18;
      const r0 = rCore + 6;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
      ctx.lineTo(cx + Math.cos(a) * (r0 + len), cy + Math.sin(a) * (r0 + len));
      ctx.stroke();
    }}

    // Rotating segmented HUD rings
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(st.t * 0.55);
    ctx.strokeStyle = hexToRgba(palette.main, 0.55);
    ctx.lineWidth = 1.6;
    ctx.setLineDash([12, 8, 4, 8]);
    ctx.beginPath();
    ctx.arc(0, 0, rCore * 1.48, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-st.t * 0.8);
    ctx.strokeStyle = "rgba(255, 107, 0, 0.45)";
    ctx.lineWidth = 1.3;
    ctx.setLineDash([6, 10]);
    ctx.beginPath();
    ctx.arc(0, 0, rCore * 1.24, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // Telemetry arcs (CPU, RAM, GPU) around reactor
    const metrics = [
      {{ pct: st.cpu, r: rCore * 1.72, col: "#00d4ff" }},
      {{ pct: st.ram, r: rCore * 1.85, col: "#34d399" }},
      {{ pct: st.gpu, r: rCore * 1.98, col: "#ff6b00" }},
    ];
    metrics.forEach((m, idx) => {{
      const val = Math.max(0, Math.min(100, Number(m.pct) || 0));
      if (val <= 0) return;
      const start = -Math.PI / 2 + idx * 0.4;
      ctx.strokeStyle = m.col;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(cx, cy, m.r, start, start + (val / 100) * Math.PI * 1.5);
      ctx.stroke();
    }});

    // Reactor core sphere
    const coreGrad = ctx.createRadialGradient(cx - 4, cy - 4, 2, cx, cy, rCore * pulse);
    coreGrad.addColorStop(0, "#ffffff");
    coreGrad.addColorStop(0.42, palette.main);
    coreGrad.addColorStop(1, "#022536");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, rCore * pulse, 0, Math.PI * 2);
    ctx.fill();

    ctx.strokeStyle = palette.main;
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.fillStyle = "#e8fdff";
    ctx.font = "bold 10px Consolas, monospace";
    ctx.textAlign = "center";
    ctx.fillText("JARVIS", cx, cy + 3);
  }}

  function drawFrame() {{
    const w = st.width;
    const h = st.height;
    const cx = w * 0.5;
    const cy = h * 0.52;
    const baseR = Math.min(w, h) * 0.40;
    const palette = stateColors();

    // Smooth pitch interpolation
    st.pitch += (st.targetPitch - st.pitch) * 0.14;
    const tilt = Math.max(0.24, Math.min(1.0, Math.sin(st.pitch)));

    // Background space gradient
    const bg = ctx.createRadialGradient(cx, cy, 20, cx, cy, Math.max(w, h) * 0.72);
    bg.addColorStop(0, "#041c2b");
    bg.addColorStop(0.55, "#010b12");
    bg.addColorStop(1, "#00060a");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    // Subtle twinkling stars
    for (let i = 0; i < STARS.length; i++) {{
      const s = STARS[i];
      const tw = 0.55 + 0.45 * Math.sin(st.t * s.sp + i);
      ctx.fillStyle = "rgba(143, 252, 255," + (s.a * tw).toFixed(3) + ")";
      ctx.beginPath();
      ctx.arc(s.x * w, s.y * h, s.r, 0, Math.PI * 2);
      ctx.fill();
    }}

    // Subtle polar grid
    ctx.strokeStyle = "rgba(0, 212, 255, 0.06)";
    ctx.lineWidth = 1;
    for (let ring = 1; ring <= 4; ring++) {{
      const rr = baseR * (ring / 4) * st.zoom;
      ctx.beginPath();
      ctx.ellipse(cx, cy, rr, rr * tilt, 0, 0, Math.PI * 2);
      ctx.stroke();
    }}

    st.hitTargets = [];

    if (st.viewId && BY_ID[st.viewId] && st.viewId !== "core") {{
      drawSubsystem(cx, cy, baseR, tilt, palette);
    }} else {{
      drawSolarSystem(cx, cy, baseR, tilt, palette);
    }}
  }}

  function drawSolarSystem(cx, cy, baseR, tilt, palette) {{
    const posById = Object.create(null);
    posById["core"] = {{ x: cx, y: cy, z: 0 }};

    const nonCore = MODULES.filter((m) => m.id !== "core");
    const n = Math.max(1, nonCore.length);

    // Draw elliptical orbit paths first
    nonCore.forEach((m, idx) => {{
      const rr = baseR * (0.28 + 0.70 * ((idx + 1) / n)) * st.zoom;
      const isSel = m.id === st.selectedId;
      ctx.strokeStyle = isSel ? "rgba(255, 107, 0, 0.46)" : "rgba(20, 96, 122, 0.34)";
      ctx.lineWidth = isSel ? 1.5 : 1;
      ctx.beginPath();
      ctx.ellipse(cx, cy, rr, rr * tilt, 0, 0, Math.PI * 2);
      ctx.stroke();

      const speed = 0.08 + (n - idx) * 0.015;
      const ang = st.yaw + idx * 2.39996 + st.t * speed;
      const px = cx + Math.cos(ang) * rr;
      const py = cy + Math.sin(ang) * rr * tilt;
      posById[m.id] = {{ x: px, y: py, z: Math.sin(ang), m: m }};
    }});

    // Dependency filaments for selected node
    const linked = DEPS[st.selectedId] || [];
    const selPos = posById[st.selectedId] || posById["core"];
    linked.forEach((targetId) => {{
      const dst = posById[targetId];
      if (!dst) return;
      ctx.strokeStyle = "rgba(0, 212, 255, 0.55)";
      ctx.lineWidth = 1.4;
      ctx.setLineDash([5, 5]);
      ctx.beginPath();
      ctx.moveTo(selPos.x, selPos.y);
      ctx.lineTo(dst.x, dst.y);
      ctx.stroke();
      ctx.setLineDash([]);
    }});

    // Scenario animated pulse particle between modules
    if (st.pulse) {{
      const age = (performance.now() - st.pulse.ts) / 1000;
      if (age <= 1.2) {{
        const p0 = posById[st.pulse.src] || posById["core"];
        const p1 = posById[st.pulse.dst] || posById["core"];
        const u = Math.min(1, age / 0.85);
        const qx = p0.x + (p1.x - p0.x) * u;
        const qy = p0.y + (p1.y - p0.y) * u;

        ctx.strokeStyle = "rgba(255, 107, 0, 0.72)";
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.stroke();

        const pg = ctx.createRadialGradient(qx, qy, 1, qx, qy, 11);
        pg.addColorStop(0, "#ffffff");
        pg.addColorStop(0.4, "#ff6b00");
        pg.addColorStop(1, "rgba(255, 107, 0, 0)");
        ctx.fillStyle = pg;
        ctx.beginPath();
        ctx.arc(qx, qy, 11, 0, Math.PI * 2);
        ctx.fill();
      }} else {{
        st.pulse = null;
      }}
    }}

    // Draw Arc-Reactor center
    const coreRad = 21 * Math.max(0.85, Math.min(1.25, st.zoom));
    drawArcReactor(cx, cy, coreRad, palette);
    st.hitTargets.push({{ x: cx, y: cy, r: coreRad + 6, id: "core", sub: null }});

    // Depth-sort planets for clean 3D overlap
    const sorted = Object.keys(posById)
      .filter((id) => id !== "core")
      .map((id) => posById[id])
      .sort((a, b) => a.z - b.z);

    sorted.forEach((entry) => {{
      const m = entry.m;
      const px = entry.x;
      const py = entry.y;
      const depthScale = 0.86 + (entry.z + 1) * 0.14;
      const rad = (m.ghost ? 6.5 : 8.5) * depthScale;
      const isSel = m.id === st.selectedId;
      const isHover = m.id === st.hoverId && st.hoverSub === null;
      const isLink = linked.includes(m.id);

      // Planet glow
      if (!m.ghost) {{
        const glow = ctx.createRadialGradient(px, py, 1, px, py, rad * 2.3);
        glow.addColorStop(0, hexToRgba(m.color1, isSel ? 0.52 : 0.30));
        glow.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(px, py, rad * 2.3, 0, Math.PI * 2);
        ctx.fill();
      }}

      ctx.beginPath();
      ctx.arc(px, py, rad, 0, Math.PI * 2);
      if (m.ghost) {{
        ctx.strokeStyle = hexToRgba(m.color1, 0.85);
        ctx.lineWidth = 1.5;
        ctx.setLineDash([3, 3]);
        ctx.stroke();
        ctx.setLineDash([]);
      }} else {{
        const grad = ctx.createRadialGradient(px - rad * 0.3, py - rad * 0.3, 1, px, py, rad);
        grad.addColorStop(0, m.color2 || "#ffffff");
        grad.addColorStop(1, m.color1 || "#00d4ff");
        ctx.fillStyle = grad;
        ctx.fill();
        ctx.strokeStyle = isSel ? "#ff6b00" : isLink ? "#ffffff" : "#00d4ff";
        ctx.lineWidth = isSel ? 2.2 : 1.1;
        ctx.stroke();
      }}

      if (isSel || isHover) {{
        ctx.strokeStyle = isSel ? "#ff6b00" : "#8ffcff";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(px, py, rad + 5.5, 0, Math.PI * 2);
        ctx.stroke();
      }}

      ctx.fillStyle = isSel ? "#ff6b00" : isHover ? "#ffffff" : "#8ffcff";
      ctx.font = (isSel ? "bold " : "") + "11px Consolas, monospace";
      ctx.textAlign = "left";
      ctx.fillText("#" + m.rk + " " + m.nm, px + rad + 6, py + 4);

      st.hitTargets.push({{ x: px, y: py, r: rad + 6, id: m.id, sub: null }});
    }});
  }}

  function drawSubsystem(cx, cy, baseR, tilt, palette) {{
    const mod = BY_ID[st.viewId] || BY_ID["core"];
    const rMain = 22 * Math.max(0.85, Math.min(1.2, st.zoom));
    drawArcReactor(cx, cy, rMain, {{ main: mod.color1 || palette.main, glow: hexToRgba(mod.color1, 0.35) }});
    ctx.fillStyle = "#e2fbff";
    ctx.font = "bold 12px Consolas, monospace";
    ctx.textAlign = "left";
    ctx.fillText(mod.nm + " · SISTEMA LOCALE", cx + rMain + 12, cy + 4);
    st.hitTargets.push({{ x: cx, y: cy, r: rMain + 8, id: "core", sub: null }});

    const subs = Array.isArray(mod.m) ? mod.m : [];
    subs.forEach((label, idx) => {{
      const rr = baseR * (0.34 + idx * 0.22) * st.zoom;
      ctx.strokeStyle = "rgba(0, 212, 255, 0.28)";
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      ctx.ellipse(cx, cy, rr, rr * tilt, 0, 0, Math.PI * 2);
      ctx.stroke();

      const ang = idx * 2.1 + st.yaw + st.t * (0.32 / (1 + idx * 0.35));
      const sx = cx + Math.cos(ang) * rr;
      const sy = cy + Math.sin(ang) * rr * tilt;
      const isHover = st.hoverId === mod.id && st.hoverSub === idx;

      ctx.fillStyle = mod.color2 || "#00d4ff";
      ctx.beginPath();
      ctx.arc(sx, sy, 9.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = isHover ? "#ff6b00" : "#8ffcff";
      ctx.lineWidth = isHover ? 2.2 : 1.3;
      ctx.stroke();

      ctx.fillStyle = isHover ? "#ffffff" : "#8ffcff";
      ctx.font = "11px Consolas, monospace";
      ctx.textAlign = "left";
      const txt = label.length > 34 ? label.slice(0, 32) + "…" : label;
      ctx.fillText(txt, sx + 14, sy + 4);

      st.hitTargets.push({{ x: sx, y: sy, r: 14, id: mod.id, sub: idx }});
    }});
  }}

  function findHit(x, y) {{
    for (let i = st.hitTargets.length - 1; i >= 0; i--) {{
      const h = st.hitTargets[i];
      const dx = x - h.x;
      const dy = y - h.y;
      if (dx * dx + dy * dy <= h.r * h.r) return h;
    }}
    return null;
  }}

  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {{
    drag = {{ x: e.clientX, y: e.clientY, moved: 0 }};
    canvas.classList.add("dragging");
  }});
  window.addEventListener("pointermove", (e) => {{
    const rect = canvas.getBoundingClientRect();
    const lx = e.clientX - rect.left;
    const ly = e.clientY - rect.top;
    if (drag) {{
      const dx = e.clientX - drag.x;
      const dy = e.clientY - drag.y;
      drag.x = e.clientX;
      drag.y = e.clientY;
      drag.moved += Math.hypot(dx, dy);
      st.yaw += dx * 0.008;
      st.targetPitch = Math.max(0.18, Math.min(1.48, st.targetPitch + dy * 0.006));
      return;
    }}
    const hit = findHit(lx, ly);
    st.hoverId = hit ? hit.id : null;
    st.hoverSub = hit ? hit.sub : null;
    canvas.style.cursor = hit ? "pointer" : "grab";
  }});
  window.addEventListener("pointerup", (e) => {{
    canvas.classList.remove("dragging");
    if (!drag) return;
    const moved = drag.moved;
    drag = null;
    if (moved > 6) return;
    const rect = canvas.getBoundingClientRect();
    const hit = findHit(e.clientX - rect.left, e.clientY - rect.top);
    if (!hit) return;
    if (hit.sub !== null) {{
      emit({{ type: "pick_sub", id: hit.id, index: hit.sub }});
    }} else if (st.viewId && hit.id === "core") {{
      st.viewId = null;
      st.selectedId = "core";
      emit({{ type: "open_system", id: null }});
    }} else {{
      st.selectedId = hit.id;
      emit({{ type: "pick", id: hit.id }});
    }}
  }});
  canvas.addEventListener("dblclick", (e) => {{
    const rect = canvas.getBoundingClientRect();
    const hit = findHit(e.clientX - rect.left, e.clientY - rect.top);
    if (!hit || hit.sub !== null) return;
    const nextId = hit.id === "core" ? null : hit.id;
    st.viewId = nextId;
    st.selectedId = hit.id;
    emit({{ type: "open_system", id: nextId }});
  }});
  canvas.addEventListener("wheel", (e) => {{
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.08 : 0.92;
    st.zoom = Math.max(0.55, Math.min(1.9, st.zoom * factor));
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
    drawFrame();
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
      if (id && id !== "core" && BY_ID[id]) {{
        st.viewId = id;
        st.selectedId = id;
      }} else {{
        st.viewId = null;
        st.selectedId = "core";
      }}
    }},
    triggerPulse(srcId, dstId) {{
      st.pulse = {{ src: srcId, dst: dstId, ts: performance.now() }};
    }},
    setAmp(level) {{
      const v = Number(level);
      if (Number.isFinite(v)) st.amp = Math.max(0, Math.min(1, v));
    }},
    setTopView(on) {{
      st.topView = Boolean(on);
      st.targetPitch = st.topView ? 1.45 : 0.42;
    }},
    setState(name) {{
      st.sysState = String(name || "IDLE").toUpperCase();
      statePill.textContent = "STATO · " + st.sysState;
    }},
    setStats(cpu, ram, gpu) {{
      if (cpu !== null && cpu !== undefined && Number.isFinite(Number(cpu))) st.cpu = Number(cpu);
      if (ram !== null && ram !== undefined && Number.isFinite(Number(ram))) st.ram = Number(ram);
      if (gpu !== null && gpu !== undefined && Number.isFinite(Number(gpu))) st.gpu = Number(gpu);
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
        page.setBackgroundColor(QColor("#00060a"))
        self.setPage(page)
        self.setMinimumSize(320, 260)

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

    def set_paused(self, paused: bool) -> None:
        self._call_js("setPaused", bool(paused))

    def shutdown(self) -> None:
        self._shutdown = True
        self._pending_calls.clear()
