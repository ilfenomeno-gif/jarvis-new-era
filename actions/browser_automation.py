"""Guarded Playwright browser actions using Jarvis's isolated browser instance."""

from __future__ import annotations

import json
from typing import Any

from core.browser_automation import BrowserAutomation

_CONFIRMATION = "Ask the user for explicit confirmation"
_ACTIONS = {
    "navigate",
    "search",
    "click",
    "type",
    "press",
    "read",
    "back",
    "forward",
    "scroll",
    "list_elements",
    "read_full",
    "highlight",
    "clear_highlights",
    "explain_page",
    "close",
}


def browser_automation(
    parameters: dict[str, Any] | None = None,
    *,
    browser_automation_client: BrowserAutomation | None = None,
    **_context: Any,
) -> str:
    values = parameters or {}
    action = values.get("action")
    if action not in _ACTIONS:
        return f"Unsupported browser action: {action!r}."
    if values.get("confirmed") is not True:
        return f"{_CONFIRMATION}: browser action '{action}'."
    if browser_automation_client is None:
        raise RuntimeError("The Jarvis browser automation service is unavailable.")

    if action == "close":
        browser_automation_client.close()
        return "Closed the isolated Jarvis automation browser."
    if action == "navigate":
        url = values.get("url")
        browser_automation_client.start()
        browser_automation_client.navigate(url)
        return "Navigated the isolated Jarvis browser to the requested URL."
    if action == "back":
        return f"Navigated back to: {browser_automation_client.go_back()}"
    if action == "forward":
        return f"Navigated forward to: {browser_automation_client.go_forward()}"
    if action == "scroll":
        direction = values.get("direction", "down")
        amount = values.get("amount", 600)
        return json.dumps(
            browser_automation_client.scroll_page(direction, amount),
            ensure_ascii=False,
        )
    if action == "search":
        return browser_automation_client.search_web(values.get("query", ""))
    if action == "click":
        selector, text = values.get("selector"), values.get("text")
        role, name = values.get("role"), values.get("name")
        targets = [
            isinstance(selector, str) and bool(selector.strip()) and not text and not role and not name,
            isinstance(text, str) and bool(text.strip()) and not selector and not role and not name,
            isinstance(role, str) and bool(role.strip())
            and isinstance(name, str) and bool(name.strip())
            and not selector and not text,
        ]
        if sum(targets) != 1:
            raise ValueError("click requires exactly one selector, text, or role/name target.")
        if targets[0]:
            browser_automation_client.click(selector)
            return f"Clicked the requested element ({selector})."
        if targets[1]:
            browser_automation_client.click_text(text)
            return f"Clicked the requested text ({text})."
        browser_automation_client.click_role(role, name)
        return f"Clicked the requested control ({role}: {name})."
    if action == "type":
        selector, text = values.get("selector"), values.get("text")
        browser_automation_client.type_text(selector, text)
        return f"Entered text into the requested element ({selector})."
    if action == "read":
        selector = values.get("selector", "body")
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("read requires a non-empty selector.")
        return browser_automation_client.get_text(selector).strip()
    if action == "list_elements":
        limit = values.get("limit", 80)
        return json.dumps(
            browser_automation_client.list_interactive_elements(limit),
            ensure_ascii=False,
        )
    if action == "read_full":
        max_chars = values.get("max_chars", 24_000)
        section_index = values.get("section_index", 0)
        return json.dumps(
            browser_automation_client.read_full_page(max_chars, section_index),
            ensure_ascii=False,
        )
    if action == "highlight":
        keywords = values.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [item.strip() for item in keywords.split(",") if item.strip()]
        color = values.get("color", "#ffe066")
        return json.dumps(
            browser_automation_client.find_and_highlight(list(keywords), color=color),
            ensure_ascii=False,
        )
    if action == "clear_highlights":
        removed = browser_automation_client.clear_highlights()
        return json.dumps({"cleared": removed}, ensure_ascii=False)
    if action == "explain_page":
        page = browser_automation_client.read_full_page(
            max_chars=values.get("max_chars", 24_000),
            section_index=values.get("section_index", 0),
        )
        elements = browser_automation_client.list_interactive_elements(
            limit=values.get("limit", 40)
        )
        keywords = values.get("keywords")
        hl = None
        if keywords:
            kw_list = (
                [item.strip() for item in keywords.split(",") if item.strip()]
                if isinstance(keywords, str)
                else list(keywords)
            )
            if kw_list:
                hl = browser_automation_client.find_and_highlight(kw_list)
        return json.dumps(
            {"page": page, "interactive_elements": elements, "highlights": hl},
            ensure_ascii=False,
        )
    selector, key = values.get("selector"), values.get("key")
    browser_automation_client.press_key(selector, key)
    return f"Pressed the requested key in the element ({selector})."


TOOL = {
    "name": "browser_automation",
    "description": (
        "Use the visible, dedicated Chrome window embedded in the GEV workspace. "
        "Actions: navigate to an HTTP(S) URL, back/forward, scroll, list_elements, "
        "read or read_full page text, highlight/clear_highlights keywords, explain_page, "
        "search via Google UI, click by CSS selector, exact text, or accessible "
        "role/name, type/press, or close. Tool actions require explicit user confirmation."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": sorted(_ACTIONS),
            },
            "url": {"type": "STRING", "description": "Absolute HTTP(S) URL."},
            "query": {"type": "STRING", "description": "Google search query."},
            "selector": {
                "type": "STRING",
                "description": "CSS selector to interact with or read; read defaults to body.",
            },
            "text": {"type": "STRING", "description": "Text to enter or click."},
            "key": {"type": "STRING", "description": "Key to press."},
            "role": {"type": "STRING", "description": "Accessible role for a click."},
            "name": {"type": "STRING", "description": "Accessible name for a role-based click."},
            "direction": {"type": "STRING", "enum": ["up", "down", "top", "bottom"]},
            "amount": {"type": "INTEGER", "description": "Scroll amount in pixels."},
            "keywords": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Keywords to find and highlight on the page.",
            },
            "color": {"type": "STRING", "description": "Highlight background color (hex/name)."},
            "max_chars": {"type": "INTEGER"},
            "section_index": {"type": "INTEGER"},
            "limit": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
    "risk_class": "destructive",
    "handler": browser_automation,
}
