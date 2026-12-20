"""Tool-declaration diet for Gemini Live: keep an approved subset and shrink descriptions.

Disabled with JARVIS_FULL_TOOLS=1 (restores the full, unmodified declaration set).
"""

from __future__ import annotations

import copy
import json
import os
import re

KEEP_TOOLS = frozenset({
    "weather_report", "web_search", "calculator", "save_memory", "recall_memory",
    "open_app", "open_website", "computer_settings", "computer_control", "browser_control",
    "cua_driver", "capture_and_analyze_screen", "accessibility_read_screen",
    "file_controller", "file_processor", "clipboard_manager", "youtube_video",
    "spotify_music_control", "smart_device_control", "pomodoro_timer", "reminder",
    "calendar_agenda", "quick_notes", "system_status", "press_key", "read_page",
    "read_active_page", "stop_reading", "terminal_run", "code_helper", "send_message",
    "flight_finder", "schedule_task", "delegate_task", "research_agent", "undo",
    "shutdown_jarvis", "organize_chat",
    "run_swarm", "subagents", "fs_sandbox", "mcp_gateway", "screen_control", "chrome_reader", "self_extension", "memory_rag", "queue_status",
})

MAX_DESCRIPTION = 150
MAX_PARAM_DESCRIPTION = 120
MAX_ENUM_PARAM_DESCRIPTION = 260  # "a | b | c" action lists must survive
MAX_TOOL_BYTES = 1500

# Heaviest tools: hand-written description, unused parameters dropped, terse parameter docs.
OVERRIDES = {
    "file_processor": {
        "description": "Act on a file the user uploaded or dropped: describe/ocr/resize, summarize, analyze, convert, transcribe.",
        "drop": {"width", "height", "scale", "quality", "timestamp", "column", "value", "condition", "ascending", "save"},
        "params": {
            "file_path": "Full path; empty = current uploaded file.",
            "action": (
                "image: describe|ocr|resize|compress|convert; pdf: summarize|extract_text|to_word; "
                "text: summarize|fix|translate_hint; csv: analyze|stats|convert; json: validate|format; "
                "code: explain|review|fix|run; audio/video: transcribe|trim|convert|info; archive: list|extract"
            ),
            "instruction": "Free-form instruction when action is not enough.",
            "format": "Target format for convert (mp3, pdf, csv, png).",
            "start": "Trim start (seconds or HH:MM:SS).",
            "end": "Trim end (seconds or HH:MM:SS).",
            "destination": "Output folder for archive extract.",
        },
    },
    "cua_driver": {
        "description": "Drive a Windows desktop app via UI Automation: launch_app/attach, get_window_state, then act with element_token.",
        "drop": {"session", "window_id", "timeout", "tool", "args_json", "element_index", "x", "y", "amount", "path"},
        "params": {
            "pid": "Process id from list_apps/attach/launch_app.",
            "element_token": "Token from get_window_state.",
            "name": "App name for launch_app/attach.",
            "title": "Window title substring for attach.",
            "text": "Text for type_text.",
            "value": "Value for set_value.",
            "key": "Key for press_key.",
            "keys": "Chord for hotkey.",
            "direction": "Scroll direction.",
            "query": "Filter for get_window_state.",
        },
    },
}


def enabled() -> bool:
    return os.environ.get("JARVIS_FULL_TOOLS", "0") != "1"


def shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    sentence_end = max(window.rfind(". "), window.rfind("; "))
    if sentence_end >= limit // 2:
        return window[: sentence_end + 1]
    return window[: window.rfind(" ")].rstrip(",;:-") if " " in window else window


def _slim_properties(schema, param_limit: int, enum_limit: int) -> None:
    if not isinstance(schema, dict):
        return
    for prop in (schema.get("properties") or {}).values():
        if not isinstance(prop, dict):
            continue
        desc = prop.get("description")
        if isinstance(desc, str):
            prop["description"] = shorten(desc, enum_limit if " | " in desc else param_limit)
        _slim_properties(prop, param_limit, enum_limit)
        if isinstance(prop.get("items"), dict):
            _slim_properties(prop["items"], param_limit, enum_limit)


def slim_declaration(decl: dict) -> dict:
    out = copy.deepcopy(decl)
    override = OVERRIDES.get(out.get("name"))
    if override:
        out["description"] = override["description"]
        props = (out.get("parameters") or {}).get("properties") or {}
        for key in override["drop"]:
            props.pop(key, None)
        for key, text in override["params"].items():
            if key in props:
                props[key]["description"] = text
        required = (out.get("parameters") or {}).get("required")
        if required:
            out["parameters"]["required"] = [r for r in required if r in props]
    out["description"] = shorten(out.get("description", ""), MAX_DESCRIPTION)
    params = out.get("parameters")
    _slim_properties(params, MAX_PARAM_DESCRIPTION, MAX_ENUM_PARAM_DESCRIPTION)
    if len(json.dumps(out, ensure_ascii=False)) > MAX_TOOL_BYTES:
        _slim_properties(params, 60, 200)
    return out


def slim_declarations(declarations: list, extra_keep=()) -> list:
    keep = KEEP_TOOLS | frozenset(extra_keep)
    return [slim_declaration(d) for d in declarations if d.get("name") in keep]
