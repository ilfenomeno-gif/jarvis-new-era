"""Whiteboard action to generate, display in the HUD, and export 13 study & geo map types."""

from __future__ import annotations

import json
from typing import Any

from core.study_maps import (
    MAP_TYPES,
    generate_study_map,
    save_study_map_export,
)

_ACTIONS = {"list_types", "generate", "export", "close"}


def study_whiteboard(
    parameters: dict[str, Any] | None = None,
    player=None,
    **_context: Any,
) -> str:
    values = parameters or {}
    action = str(values.get("action", "")).strip().casefold()
    if action not in _ACTIONS:
        return json.dumps(
            {"ok": False, "error": f"Unsupported action {action!r}; use {', '.join(sorted(_ACTIONS))}."},
            ensure_ascii=False,
        )

    try:
        if action == "list_types":
            return json.dumps({"ok": True, "map_types": MAP_TYPES}, ensure_ascii=False)

        if action == "close":
            cmd = getattr(player, "hud_command", None) if player is not None else None
            if callable(cmd):
                cmd("study_board_close")
            return json.dumps({"ok": True, "action": "close"}, ensure_ascii=False)

        map_type = str(values.get("map_type") or "mind_map").strip().casefold()
        title = str(values.get("title") or "Mappa di Studio").strip()
        data = values.get("data")
        if isinstance(data, str) and data.strip():
            data = json.loads(data)
        theme = str(values.get("theme") or "dark").strip().casefold()

        generated = generate_study_map(map_type, title, data if isinstance(data, dict) else {}, theme=theme)
        saved_path = None
        if action == "export" or values.get("save") is True:
            fmt = str(values.get("format") or "svg").strip().casefold()
            saved_path = str(
                save_study_map_export(
                    generated["title"],
                    generated["svg"],
                    generated["html"],
                    fmt=fmt,
                )
            )

        hud_sent = False
        if action == "generate":
            cmd = getattr(player, "hud_command", None) if player is not None else None
            if callable(cmd):
                cmd(
                    "study_board_show",
                    title=generated["title"],
                    map_type=generated["map_type"],
                    label=generated["label"],
                    svg=generated["svg"],
                )
                hud_sent = True

        return json.dumps(
            {
                "ok": True,
                "action": action,
                "map_type": generated["map_type"],
                "label": generated["label"],
                "title": generated["title"],
                "hud_displayed": hud_sent,
                "saved_path": saved_path,
                "svg_bytes": len(generated["svg"].encode("utf-8")),
            },
            ensure_ascii=False,
        )
    except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


TOOL = {
    "name": "study_whiteboard",
    "description": (
        "Interactive HUD whiteboard generating clean vector study & geographic maps with "
        "pan/zoom and SVG/PNG/HTML export. Supports 13 map types: mind_map, concept_map, "
        "bullet_map, thematic_map, physical_map, political_map, timeline, ishikawa, "
        "comparison_matrix, flowchart, cornell_notes, venn, and tree_pyramid. "
        "When the user asks to open or create conceptual or study maps (e.g. 'apri mappe concettuali', "
        "'mappa concettuale', 'mappa mentale'), call action='generate' directly with the matching "
        "map_type (e.g. map_type='concept_map') instead of calling list_types first."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": sorted(_ACTIONS)},
            "map_type": {"type": "STRING", "enum": sorted(MAP_TYPES)},
            "title": {"type": "STRING", "description": "Map title."},
            "data": {"type": "OBJECT", "description": "Structured map content (branches, nodes, edges, regions, events, steps, sets, rows)."},
            "theme": {"type": "STRING", "enum": ["dark", "light"], "default": "dark"},
            "save": {"type": "BOOLEAN", "default": False},
            "format": {"type": "STRING", "enum": ["svg", "html"], "default": "svg"},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": study_whiteboard,
}
