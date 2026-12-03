"""Action to communicate with external web chatbots (DeepSeek, ChatGPT, Claude) via persistent Chrome."""

from __future__ import annotations

import atexit
import json
import logging
import threading
from typing import Any

from core.web_chatbot_bridge import ADAPTERS, WebChatbotBridge

_ACTIONS = {"open", "ask", "read_last", "new_chat", "status", "list_providers"}
_CONFIRM_ACTIONS = {"ask", "new_chat"}

_BRIDGE_LOCK = threading.Lock()
_DEFAULT_BRIDGE: WebChatbotBridge | None = None
_LOG = logging.getLogger(__name__)


def _get_bridge(custom: WebChatbotBridge | None = None) -> WebChatbotBridge:
    if custom is not None:
        return custom
    global _DEFAULT_BRIDGE
    with _BRIDGE_LOCK:
        if _DEFAULT_BRIDGE is None:
            _DEFAULT_BRIDGE = WebChatbotBridge()
        return _DEFAULT_BRIDGE


def close_default_bridge() -> None:
    """Close and clear the shared web chatbot browser bridge if initialized."""
    global _DEFAULT_BRIDGE
    with _BRIDGE_LOCK:
        bridge = _DEFAULT_BRIDGE
        _DEFAULT_BRIDGE = None
    if bridge is None:
        return
    try:
        bridge.close()
    except Exception as exc:
        _LOG.debug("Failed to close default web chatbot bridge: %s", type(exc).__name__)


atexit.register(close_default_bridge)


def web_chatbot(
    parameters: dict[str, Any] | None = None,
    *,
    web_chatbot_bridge: WebChatbotBridge | None = None,
    **_context: Any,
) -> str:
    values = parameters or {}
    action = str(values.get("action", "")).strip().casefold()
    if action not in _ACTIONS:
        return json.dumps(
            {"ok": False, "error": f"Unsupported action {action!r}; use {', '.join(sorted(_ACTIONS))}."},
            ensure_ascii=False,
        )
    if action in _CONFIRM_ACTIONS and values.get("confirmed") is not True:
        return json.dumps(
            {"ok": False, "error": "explicit_confirmation_required", "action": action},
            ensure_ascii=False,
        )

    try:
        if action == "list_providers":
            return json.dumps(
                {
                    "ok": True,
                    "providers": {name: {"url": ad.url} for name, ad in ADAPTERS.items()},
                },
                ensure_ascii=False,
            )

        bridge = _get_bridge(web_chatbot_bridge)
        provider = str(values.get("provider") or "deepseek").strip().casefold()
        custom_url = values.get("url")

        if action == "status":
            return json.dumps(bridge.status(), ensure_ascii=False)
        if action == "open":
            return json.dumps(bridge.open_provider(provider=provider, custom_url=custom_url), ensure_ascii=False)
        if action == "read_last":
            return json.dumps(
                bridge.read_last_response(provider=provider, custom_url=custom_url),
                ensure_ascii=False,
            )
        if action == "new_chat":
            return json.dumps(bridge.new_chat(provider=provider, custom_url=custom_url), ensure_ascii=False)

        # ask
        res = bridge.ask(
            str(values.get("prompt") or ""),
            provider=provider,
            custom_url=custom_url,
            deepthink=bool(values.get("deepthink", False)),
            search=bool(values.get("search", False)),
            timeout_s=float(values.get("timeout_s", 90.0)),
        )
        return json.dumps(res, ensure_ascii=False)
    except (LookupError, OSError, PermissionError, RuntimeError, TypeError, ValueError) as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


TOOL = {
    "name": "web_chatbot",
    "description": (
        "Interact with external web AI chatbots (DeepSeek default, ChatGPT, Claude, Perplexity, "
        "or custom URL) inside Jarvis's persistent visible Chrome profile. User logs in manually once "
        "and completes any human verification; Jarvis never bypasses logins or CAPTCHAs. "
        "Actions: list_providers, open, ask (requires confirmed=true), read_last, new_chat, status."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": sorted(_ACTIONS)},
            "provider": {"type": "STRING", "enum": sorted(ADAPTERS), "default": "deepseek"},
            "url": {"type": "STRING", "description": "Optional custom URL for generic/enterprise chatbot."},
            "prompt": {"type": "STRING", "description": "Prompt text to send with action='ask'."},
            "deepthink": {"type": "BOOLEAN", "default": False},
            "search": {"type": "BOOLEAN", "default": False},
            "timeout_s": {"type": "NUMBER", "default": 90},
            "confirmed": {"type": "BOOLEAN", "description": "Required true for ask and new_chat."},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": web_chatbot,
}
