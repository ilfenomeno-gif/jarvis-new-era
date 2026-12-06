"""Whiteboard action to generate, display in the HUD, and export 13 study & geo map types."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from core.study_maps import (
    MAP_TYPES,
    generate_study_map,
    save_study_map_export,
)

_ACTIONS = {"list_types", "generate", "export", "close"}
_BASE_DIR = Path(__file__).resolve().parents[1]


def _has_rich_map_data(map_type: str, data: Any) -> bool:
    if not isinstance(data, dict) or not data:
        return False
    if map_type == "concept_map":
        nodes = data.get("nodes") or data.get("concepts") or data.get("items") or []
        edges = data.get("edges") or data.get("links") or data.get("relations") or []
        return isinstance(nodes, list) and (len(nodes) >= 3 or (len(nodes) >= 2 and bool(edges)))
    if map_type == "mind_map":
        branches = data.get("branches") or data.get("nodes") or []
        return isinstance(branches, list) and len(branches) >= 2
    if map_type == "timeline":
        events = data.get("events") or data.get("items") or data.get("timeline") or []
        return isinstance(events, list) and len(events) >= 2
    if map_type == "flowchart":
        steps = data.get("steps") or data.get("nodes") or data.get("stages") or []
        return isinstance(steps, list) and len(steps) >= 2
    return any(bool(v) for v in data.values())


def _fallback_rich_data(map_type: str, title: str) -> dict[str, Any]:
    t = str(title or "Argomento").strip() or "Argomento"
    if map_type == "concept_map":
        return {
            "nodes": [
                {"id": "1", "label": t, "level": 0},
                {"id": "2", "label": f"Origini di {t[:20]}", "level": 1},
                {"id": "3", "label": "Struttura e Principi", "level": 1},
                {"id": "4", "label": "Fasi / Elementi Chiave", "level": 2},
                {"id": "5", "label": "Autori / Protagonisti", "level": 2},
                {"id": "6", "label": "Impatto ed Eredità", "level": 2},
            ],
            "edges": [
                {"from": "1", "to": "2", "label": "nasce da"},
                {"from": "1", "to": "3", "label": "si fonda su"},
                {"from": "2", "to": "4", "label": "sviluppa"},
                {"from": "3", "to": "5", "label": "coinvolge"},
                {"from": "4", "to": "6", "label": "produce"},
            ],
        }
    if map_type == "mind_map":
        return {
            "center": t,
            "branches": [
                {"label": "Contesto Storico", "children": ["Origini", "Evoluzione"]},
                {"label": "Concetti Chiave", "children": ["Principi", "Definizioni"]},
                {"label": "Protagonisti / Casi", "children": ["Elementi centrali", "Esempi"]},
                {"label": "Eredità & Collegamenti", "children": ["Impatti", "Sintesi"]},
            ],
        }
    if map_type == "timeline":
        return {
            "events": [
                {"date": "Fase 1", "label": f"Origini: {t[:20]}", "detail": "Contesto e premesse"},
                {"date": "Fase 2", "label": "Espansione", "detail": "Sviluppi principali"},
                {"date": "Fase 3", "label": "Apogeo", "detail": "Momento chiave"},
                {"date": "Fase 4", "label": "Trasformazione", "detail": "Impatto ed eredità"},
            ]
        }
    if map_type == "flowchart":
        return {
            "steps": [
                {"label": f"Tema: {t[:24]}", "kind": "start"},
                {"label": "Analisi contesto e fonti", "kind": "process"},
                {"label": "Identifica nodi e relazioni", "kind": "process"},
                {"label": "Sintesi verificata?", "kind": "decision", "yes": "Esporta", "no": "Approfondisci"},
                {"label": "Mappa completata", "kind": "end"},
            ]
        }
    return {}


def _ensure_rich_map_data(map_type: str, title: str, data: Any) -> dict[str, Any]:
    if _has_rich_map_data(map_type, data):
        return data
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            from google import genai
            from google.genai import types

            from core.api_keys import gemini_api_key

            key = gemini_api_key(_BASE_DIR / "config")
            if key:
                client = genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(timeout=7000),
                )
                prompt = (
                    f"Genera SOLO JSON valido in italiano (senza markdown) per una '{map_type}' "
                    f"sul tema '{title}'. "
                    "Regole schema: per concept_map restituisci {\"nodes\":[{\"id\":\"n1\",\"label\":\"...\",\"level\":0..2}], "
                    "\"edges\":[{\"from\":\"n1\",\"to\":\"n2\",\"label\":\"...\"}]} con 6-8 nodi reali del tema e 5-8 frecce. "
                    "Per mind_map restituisci {\"center\":\"...\",\"branches\":[{\"label\":\"...\",\"children\":[\"...\",\"...\"]}]} con 4-6 rami reali. "
                    "Per timeline restituisci {\"events\":[{\"date\":\"...\",\"label\":\"...\",\"detail\":\"...\"}]} con 5-7 eventi storici/fasi reali. "
                    "Per flowchart restituisci {\"steps\":[{\"label\":\"...\",\"kind\":\"start|process|decision|end\"}]} con 5-7 passaggi reali."
                )
                resp = client.models.generate_content(model="gemini-flash-latest", contents=prompt)
                raw_txt = getattr(resp, "text", "") or ""
                cleaned = re.sub(r"^```(?:json)?|```$", "", raw_txt.strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
                parsed = json.loads(cleaned)
                if _has_rich_map_data(map_type, parsed):
                    return parsed
        except Exception:
            pass
    return _fallback_rich_data(map_type, title)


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
        enriched = _ensure_rich_map_data(map_type, title, data if isinstance(data, dict) else {})

        generated = generate_study_map(map_type, title, enriched, theme=theme)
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
        "When the user asks to create or show any study map (e.g. 'fai mappa concettuale epoca romana', "
        "'mappa mentale filosofia'), ALWAYS call action='generate' AND pass a populated `data` object "
        "with at least 5-8 specific domain nodes/branches/events for that topic — NEVER pass only the title."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": sorted(_ACTIONS)},
            "map_type": {"type": "STRING", "enum": sorted(MAP_TYPES)},
            "title": {"type": "STRING", "description": "Map title."},
            "data": {
                "type": "OBJECT",
                "description": (
                    "Required structured domain content (never empty): "
                    "concept_map -> {nodes:[{id,label,level:0..2}], edges:[{from,to,label}]}; "
                    "mind_map -> {center, branches:[{label, children:[...]}]}; "
                    "timeline -> {events:[{date,label,detail}]}; "
                    "flowchart -> {steps:[{label,kind:'start'|'process'|'decision'|'end'}]}."
                ),
            },
            "theme": {"type": "STRING", "enum": ["dark", "light"], "default": "dark"},
            "save": {"type": "BOOLEAN", "default": False},
            "format": {"type": "STRING", "enum": ["svg", "html"], "default": "svg"},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": study_whiteboard,
}
