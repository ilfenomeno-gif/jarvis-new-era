"""Lets Jarvis drive the HUD 3D map (open a system, run a scenario, tour, …).

The HUD (core/jarvis_hud.html, the JARVIS 3D map) listens for "command" events
from the HudBridge. This action is how the MODEL asks for them — so Jarvis can
use its own HTML UI instead of the user clicking.
"""
from __future__ import annotations

import math

from core import outcome

# Systems on the 3D map (ids in jarvis_hud.html / native_hud_data).
_SYSTEMS = (
    "core", "router", "actions", "guard", "hud", "memory", "task", "plugins",
    "skill", "conn", "browser", "vision", "gen3d", "gev", "dash", "vsc", "astral",
)
# Demo scenarios on the HUD.
_SCENARIOS = (
    "Apri Netflix", "Spegni il PC", "Task multi-fase", "Genera modello 3D",
    "Interroga GEV", "Usa una skill",
)
_RINGS = ("dati", "sistema", "plugins", "azioni", "telemetry")
_PANELS = ("dati", "sistema", "plugins", "chat", "close")
_RING_ACTIONS = (
    "remote", "fullscreen", "desktop_shortcut", "autostart", "customize",
    "audio", "memory", "plugins", "dictation", "gev", "whiteboard",
    "connections", "toggle_2d_safe", "export_json",
)
_ACTIONS = (
    "open_system", "pick", "tour", "run", "say", "set_task",
    "top_view", "reveal", "map_view",
    "open_ring", "close_ring", "zoom", "open_panel", "toggle_2d_safe", "ring_action",
    "status",
)


def hud_control(parameters: dict, player=None, **_ignored) -> str:
    params = parameters or {}
    action = str(params.get("action", "")).strip().lower()
    if action not in _ACTIONS:
        return outcome.failed("hud_control", f"unknown action {action!r}",
                              available=", ".join(_ACTIONS))
    if action == "status":
        return outcome.done(
            "hud_control",
            action="status",
            rings=", ".join(_RINGS),
            panels=", ".join(_PANELS),
            ring_actions=", ".join(_RING_ACTIONS),
        )
    command = getattr(player, "hud_command", None) if player is not None else None
    if not callable(command):
        return outcome.failed("hud_control", "the HUD is not available")

    if action in ("open_system", "pick"):
        sys_id = str(params.get("system", "")).strip().lower()
        if sys_id not in _SYSTEMS:
            return outcome.failed("hud_control", f"unknown system {sys_id!r}",
                                  available=", ".join(_SYSTEMS))
        command(action, id=sys_id)
        return outcome.done("hud_control", action=action, system=sys_id)

    if action == "open_ring":
        ring = str(params.get("ring", "")).strip().lower()
        if ring == "quick":
            ring = "azioni"
        if ring not in _RINGS:
            return outcome.failed("hud_control", f"unknown ring {ring!r}",
                                  available=", ".join(_RINGS))
        kwargs: dict = {"ring": ring}
        section = params.get("section")
        if section is not None and section != "":
            kwargs["section"] = section
        sub_index = params.get("sub_index")
        if isinstance(sub_index, int) and not isinstance(sub_index, bool) and sub_index >= 0:
            kwargs["sub_index"] = sub_index
        command("open_ring", **kwargs)
        return outcome.done("hud_control", action="open_ring", ring=ring)

    if action == "close_ring":
        command("close_ring")
        return outcome.done("hud_control", action="close_ring")

    if action == "zoom":
        reset = bool(params.get("reset", False))
        level = params.get("level")
        delta = params.get("delta")
        kwargs = {}
        if reset:
            kwargs["reset"] = True
        elif isinstance(level, (int, float)) and not isinstance(level, bool) and math.isfinite(level):
            kwargs["level"] = max(0.65, min(2.4, float(level)))
        elif isinstance(delta, (int, float)) and not isinstance(delta, bool) and math.isfinite(delta):
            kwargs["delta"] = max(-1.0, min(1.0, float(delta)))
        else:
            return outcome.failed(
                "hud_control",
                "zoom requires numeric level (0.65-2.4), delta, or reset=true",
            )
        command("zoom", **kwargs)
        return outcome.done("hud_control", action="zoom", **kwargs)

    if action == "open_panel":
        panel = str(params.get("panel", "")).strip().lower()
        if panel not in _PANELS:
            return outcome.failed("hud_control", f"unknown panel {panel!r}",
                                  available=", ".join(_PANELS))
        command("open_panel", panel=panel)
        return outcome.done("hud_control", action="open_panel", panel=panel)

    if action == "toggle_2d_safe":
        on = params.get("on")
        kwargs = {"on": on} if isinstance(on, bool) else {}
        command("toggle_2d_safe", **kwargs)
        return outcome.done("hud_control", action="toggle_2d_safe")

    if action == "ring_action":
        target = str(params.get("target", "")).strip().lower()
        if target not in _RING_ACTIONS:
            return outcome.failed("hud_control", f"unknown target {target!r}",
                                  available=", ".join(_RING_ACTIONS))
        command("ring_action", target=target)
        return outcome.done("hud_control", action="ring_action", target=target)

    if action == "tour":
        command("tour")
        return outcome.done("hud_control", action="tour")

    if action == "run":
        scenario = str(params.get("scenario", "")).strip()
        if scenario not in _SCENARIOS:
            return outcome.failed("hud_control", f"unknown scenario {scenario!r}",
                                  available=", ".join(_SCENARIOS))
        command("run", scenario=scenario)
        return outcome.done("hud_control", action="run", scenario=scenario)

    if action == "say":
        text = str(params.get("text", "")).strip()
        if not text:
            return outcome.failed("hud_control", "empty text")
        command("say", text=text)
        return outcome.done("hud_control", action="say")

    # set_task
    if action == "set_task":
        progress = params.get("progress", 0)
        status = str(params.get("status", "idle"))
        command("set_task", progress=progress, status=status)
        return outcome.done("hud_control", action="set_task", status=status)

    if action == "map_view":
        command("map_view")
        return outcome.done("hud_control", action=action)

    # top_view / reveal (Iris) — optional on=true|false to force, omit to toggle
    on = params.get("on")
    kwargs = {} if not isinstance(on, bool) else {"on": on}
    command(action, **kwargs)
    return outcome.done("hud_control", action=action)


TOOL = {
    "name": "hud_control",
    "description": (
        "Controls JARVIS's own Robotic Rings HUD UI. Use this whenever the user asks JARVIS to "
        "open/close a ring, drill into ring sections/sub-sections, zoom in/out, switch side panels, "
        "toggle 2D Safe mode, or trigger any option from the outer robotic ring. "
        "action=status lists the available rings, panels and ring actions (no UI change). "
        "New ring actions: "
        "action=open_ring with ring=" + "|".join(_RINGS) + " (and optional section index or label + sub_index) "
        "fans out that robotic ring on screen; "
        "action=close_ring collapses all open arcs; "
        "action=zoom with level=0.65..2.4, delta=… or reset=true zooms the robotic rings; "
        "action=open_panel with panel=" + "|".join(_PANELS) + " opens or closes the native drawer; "
        "action=toggle_2d_safe (optional on=true|false) toggles the custom 2D Safe view; "
        "action=ring_action with target=" + "|".join(_RING_ACTIONS) + " executes any outer ring button. "
        "Also supports open_system/pick (" + "|".join(_SYSTEMS) + "), tour, run (" + "|".join(_SCENARIOS) + "), "
        "say, set_task, top_view, map_view, and reveal (optional on=true|false; use action='reveal' "
        "with on=true when the user says 'apri iris' or 'mostra iris' to reveal/restore the Iris HUD)."
    ),
    "risk_class": "read",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": ", ".join(_ACTIONS)},
            "ring": {"type": "STRING", "description": "Ring to open: " + ", ".join(_RINGS)},
            "section": {"type": "STRING", "description": "Optional section label or index inside open_ring."},
            "sub_index": {"type": "INTEGER", "description": "Optional 0-based sub-section point index."},
            "level": {"type": "NUMBER", "description": "Zoom level 0.65-2.4 for action=zoom."},
            "delta": {"type": "NUMBER", "description": "Relative zoom delta (e.g. 0.25 or -0.25)."},
            "reset": {"type": "BOOLEAN", "description": "Set true to reset ring zoom and pan."},
            "panel": {"type": "STRING", "description": "Panel for action=open_panel: " + ", ".join(_PANELS)},
            "target": {"type": "STRING", "description": "Action on robotic ring: " + ", ".join(_RING_ACTIONS)},
            "system": {"type": "STRING", "description": ", ".join(_SYSTEMS)},
            "scenario": {"type": "STRING", "description": ", ".join(_SCENARIOS)},
            "text": {"type": "STRING", "description": "Text for action=say."},
            "progress": {"type": "NUMBER", "description": "0-100 for action=set_task."},
            "status": {"type": "STRING", "description": "Status for action=set_task."},
            "on": {"type": "BOOLEAN", "description": "Optional on/off for toggle_2d_safe, top_view, reveal."},
        },
        "required": ["action"],
    },
    "handler": hud_control,
}
