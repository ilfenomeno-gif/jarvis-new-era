"""Unified screen perception (UIA + OCR) and unblocked read-only web inspection."""

from __future__ import annotations

import json
from typing import Any

from core import computer_use
from core.browser_automation import BrowserAutomation

_DESKTOP_ACTIONS = {"read_advanced", "find_on_screen", "click_label"}
_WEB_READ_ACTIONS = {
    "web_read_full",
    "web_list_elements",
    "web_highlight",
    "web_clear_highlights",
    "web_explain_page",
}


def _normalize_keywords(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _collect_desktop_state(language: str = "eng", min_confidence: float = 45.0) -> dict[str, Any]:
    warnings: list[str] = []
    window_tree: dict[str, Any] = {}
    controls: list[dict[str, Any]] = []
    ocr_words: list[dict[str, Any]] = []

    try:
        window_tree = computer_use.active_window_tree()
        controls = list(window_tree.get("controls", []))
    except (OSError, PermissionError, RuntimeError, ValueError) as exc:
        warnings.append(f"uia: {exc}")

    try:
        ocr_words = computer_use.ocr_screen(language=language, min_confidence=float(min_confidence))
    except (OSError, PermissionError, RuntimeError, ValueError) as exc:
        warnings.append(f"ocr: {exc}")

    labels = [
        {
            "name": item.get("name", ""),
            "control_type": item.get("control_type", ""),
            "x": item.get("x", 0),
            "y": item.get("y", 0),
            "width": item.get("width", 0),
            "height": item.get("height", 0),
            "center_x": int(item.get("x", 0)) + int(item.get("width", 0)) // 2,
            "center_y": int(item.get("y", 0)) + int(item.get("height", 0)) // 2,
            "enabled": bool(item.get("enabled", True)),
        }
        for item in controls
        if item.get("name")
    ]
    ocr_text = " ".join(str(word.get("text", "")) for word in ocr_words).strip()
    return {
        "ok": bool(controls or ocr_words),
        "window": {
            "hwnd": window_tree.get("hwnd"),
            "title": window_tree.get("title", ""),
            "process": window_tree.get("process", ""),
            "bounds": window_tree.get("bounds"),
        },
        "controls": labels[:120],
        "ocr_text": ocr_text[:6000],
        "ocr_words": ocr_words[:150],
        "warnings": warnings,
    }


def _find_matches(state: dict[str, Any], query: str) -> list[dict[str, Any]]:
    needle = " ".join(query.strip().casefold().split())
    if not needle:
        raise ValueError("query/label must be non-empty.")

    matches: list[dict[str, Any]] = []
    for ctrl in state.get("controls", []):
        name = " ".join(str(ctrl.get("name", "")).split())
        if not name:
            continue
        folded = name.casefold()
        if needle in folded:
            matches.append({
                "source": "uia",
                "exact": folded == needle,
                "label": name,
                "control_type": ctrl.get("control_type", ""),
                "center_x": int(ctrl.get("center_x", 0)),
                "center_y": int(ctrl.get("center_y", 0)),
                "enabled": bool(ctrl.get("enabled", True)),
            })

    for word in state.get("ocr_words", []):
        text = " ".join(str(word.get("text", "")).split())
        if not text:
            continue
        folded = text.casefold()
        if needle in folded:
            x, y = int(word.get("x", 0)), int(word.get("y", 0))
            w, h = int(word.get("width", 0)), int(word.get("height", 0))
            matches.append({
                "source": "ocr",
                "exact": folded == needle,
                "label": text,
                "control_type": "ocr_word",
                "center_x": x + w // 2,
                "center_y": y + h // 2,
                "enabled": True,
            })

    matches.sort(key=lambda item: (0 if item["source"] == "uia" else 1, 0 if item["exact"] else 1))
    return matches


def screen_assistant(
    parameters: dict[str, Any] | None = None,
    *,
    browser_automation_client: BrowserAutomation | None = None,
    **_context: Any,
) -> str:
    values = parameters or {}
    action = str(values.get("action", "")).strip().casefold()
    if action not in _DESKTOP_ACTIONS and action not in _WEB_READ_ACTIONS:
        allowed = ", ".join(sorted(_DESKTOP_ACTIONS | _WEB_READ_ACTIONS))
        return json.dumps({"ok": False, "error": f"Unsupported action {action!r}; use {allowed}."})

    if action in _DESKTOP_ACTIONS:
        language = str(values.get("language", "eng") or "eng").strip()
        min_conf = float(values.get("min_confidence", 45.0))
        state = _collect_desktop_state(language=language, min_confidence=min_conf)
        if action == "read_advanced":
            return json.dumps(state, ensure_ascii=False)
        query = str(values.get("query") or values.get("label") or "").strip()
        matches = _find_matches(state, query)
        if action == "find_on_screen":
            return json.dumps(
                {"ok": True, "query": query, "count": len(matches), "matches": matches[:25]},
                ensure_ascii=False,
            )
        # click_label requires explicit confirmation
        if not matches:
            return json.dumps({"ok": False, "error": "label_not_found", "label": query}, ensure_ascii=False)
        target = matches[0]
        if values.get("confirmed") is not True:
            return json.dumps(
                {
                    "ok": False,
                    "error": "explicit_confirmation_required",
                    "target": target,
                },
                ensure_ascii=False,
            )
        if computer_use.emergency_stop_triggered():
            return json.dumps({"ok": False, "error": "computer_use_stopped"})
        res = computer_use.execute_input(
            {
                "action": "click",
                "x": target["center_x"],
                "y": target["center_y"],
                "button": values.get("button", "left"),
                "confirmed": True,
            }
        )
        return json.dumps({"ok": True, "clicked": target, "input_result": res}, ensure_ascii=False)

    # Read-only Web perception (no confirmation wall)
    if browser_automation_client is None:
        return json.dumps({"ok": False, "error": "browser_automation_unavailable"})

    if action == "web_read_full":
        return json.dumps(
            browser_automation_client.read_full_page(
                max_chars=int(values.get("max_chars", 24_000)),
                section_index=int(values.get("section_index", 0)),
            ),
            ensure_ascii=False,
        )
    if action == "web_list_elements":
        return json.dumps(
            {
                "ok": True,
                "elements": browser_automation_client.list_interactive_elements(
                    limit=int(values.get("limit", 80))
                ),
            },
            ensure_ascii=False,
        )
    if action == "web_highlight":
        keywords = _normalize_keywords(values.get("keywords"))
        color = str(values.get("color", "#ffe066"))
        return json.dumps(
            browser_automation_client.find_and_highlight(
                keywords,
                color=color,
                scroll_to_first=bool(values.get("scroll_to_first", True)),
            ),
            ensure_ascii=False,
        )
    if action == "web_clear_highlights":
        removed = browser_automation_client.clear_highlights()
        return json.dumps({"ok": True, "cleared": removed}, ensure_ascii=False)

    # web_explain_page
    page = browser_automation_client.read_full_page(
        max_chars=int(values.get("max_chars", 24_000)),
        section_index=int(values.get("section_index", 0)),
    )
    elements = browser_automation_client.list_interactive_elements(
        limit=int(values.get("limit", 40))
    )
    keywords = _normalize_keywords(values.get("keywords"))
    highlights = (
        browser_automation_client.find_and_highlight(keywords)
        if keywords
        else None
    )
    return json.dumps(
        {"ok": True, "page": page, "interactive_elements": elements, "highlights": highlights},
        ensure_ascii=False,
    )


TOOL = {
    "name": "screen_assistant",
    "description": (
        "Read-first hybrid assistant for desktop screen (Windows UIA + OCR) and "
        "embedded web page inspection. Desktop: read_advanced, find_on_screen, click_label "
        "(requires confirmed=true). Web (read-only, immediate): web_read_full, web_list_elements, "
        "web_highlight keywords in the DOM, web_clear_highlights, and web_explain_page."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": sorted(_DESKTOP_ACTIONS | _WEB_READ_ACTIONS),
            },
            "query": {"type": "STRING", "description": "Label or text to search on screen."},
            "label": {"type": "STRING", "description": "Visible control label to click."},
            "button": {"type": "STRING", "enum": ["left", "right", "middle"]},
            "language": {"type": "STRING", "default": "eng"},
            "min_confidence": {"type": "NUMBER", "default": 45},
            "keywords": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Keywords to highlight in the web page.",
            },
            "color": {"type": "STRING", "default": "#ffe066"},
            "max_chars": {"type": "INTEGER", "default": 24000},
            "section_index": {"type": "INTEGER", "default": 0},
            "limit": {"type": "INTEGER", "default": 80},
            "confirmed": {"type": "BOOLEAN", "description": "Required true for click_label."},
        },
        "required": ["action"],
    },
    "risk_class": "read",
    "handler": screen_assistant,
}
