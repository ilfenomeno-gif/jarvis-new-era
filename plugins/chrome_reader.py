"""One-call reader for the user's already-open Chrome (chrome-devtools MCP).

Wraps the two-step list_pages -> take_snapshot sequence so the live model needs a single tool call.
Read-only: it never navigates, clicks or types.
"""
from __future__ import annotations

import json
import re

PLUGIN = {
    "name": "chrome_reader",
    "description": (
        "Read the page the user has open in Chrome (needs Chrome started with --remote-debugging-port=9222). "
        "action='read_active_page' lists the tabs, picks the selected one (else the first) and returns its "
        "text snapshot in ONE call. Optional page_index picks another tab number from the list."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "read_active_page (default)"},
            "page_index": {"type": "INTEGER", "description": "Tab number from list_pages to read instead of the active one."},
        },
        "required": [],
    },
    "sandboxed": False,
}

SERVER = "chrome-devtools"
_PAGE_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:page\s+)?(\d+)\s*:\s*(.*)$", re.I)


def _gateway():
    from plugins import mcp_gateway

    return mcp_gateway


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _is_gateway_error(text) -> bool:
    return not isinstance(text, str) or text.startswith("Sir, ")


def parse_page_id(listing: str, preferred: int | None = None) -> int | None:
    """Page id from a list_pages answer: `preferred` if listed, else the [selected] tab, else the first numbered line."""
    pages = []
    for line in str(listing).splitlines():
        match = _PAGE_LINE_RE.match(line)
        if match:
            pages.append((int(match.group(1)), "[selected]" in match.group(2).lower()))
    if not pages:
        return None
    if preferred is not None and any(pid == preferred for pid, _ in pages):
        return preferred
    return next((pid for pid, selected in pages if selected), pages[0][0])


def read_active_page(page_index=None) -> dict:
    gateway = _gateway()
    listing = gateway.run({"action": "call", "server": SERVER, "tool": "list_pages", "arguments_json": "{}"})
    if _is_gateway_error(listing):
        return {"ok": False, "error": f"list_pages failed: {listing}"}
    preferred = page_index if isinstance(page_index, int) and not isinstance(page_index, bool) else None
    page_id = parse_page_id(listing, preferred)
    if page_id is None:
        return {"ok": False, "error": "No open Chrome page found. Start Chrome with --remote-debugging-port=9222.",
                "pages": str(listing)[:500]}
    snapshot = gateway.run({
        "action": "call", "server": SERVER, "tool": "take_snapshot",
        "arguments_json": json.dumps({"pageId": page_id}),
    })
    if _is_gateway_error(snapshot):
        # Older chrome-devtools-mcp builds take no pageId and snapshot the selected page.
        snapshot = gateway.run({"action": "call", "server": SERVER, "tool": "take_snapshot", "arguments_json": "{}"})
    if _is_gateway_error(snapshot):
        return {"ok": False, "page_id": page_id, "error": f"take_snapshot failed: {snapshot}"}
    return {"ok": True, "page_id": page_id, "snapshot": snapshot}


def run(parameters: dict, player=None, session_memory=None) -> str:
    parameters = parameters or {}
    action = str(parameters.get("action") or "read_active_page").strip().lower()
    if action != "read_active_page":
        return _json({"ok": False, "error": f"Unknown action {action!r}; use read_active_page."})
    try:
        result = read_active_page(parameters.get("page_index"))
    except Exception as exc:  # noqa: BLE001 - never crash the live session
        return _json({"ok": False, "error": str(exc)})
    # Return the snapshot text itself on success: it is what the model needs to read.
    return result["snapshot"] if result["ok"] else _json(result)
