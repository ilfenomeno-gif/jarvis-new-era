"""Voice filler and timeout for slow Live tool calls.

If a tool is still running after FILLER_AFTER_S, a short canned phrase is spoken locally (the Live model
is paused waiting for the tool response). Tools exceeding TOOL_TIMEOUT_S are cancelled and answered with
an explicit error so the model can tell the user to retry.

Disabled with JARVIS_TOOL_FILLER=0 (restores the plain blocking call).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable

FILLER_AFTER_S = 1.5
TOOL_TIMEOUT_S = 8.0
TIMEOUT_MESSAGE = "Ci sta mettendo troppo, riprova"

# Legitimately long tools: they get the filler but are never cut by this timeout.
# Vision has its own process timeout and must return its actual result to Live.
NO_TIMEOUT_TOOLS = frozenset({
    "research_agent", "code_helper", "terminal_run", "file_processor", "delegate_task",
    "capture_and_analyze_screen",
})

_FILLERS = {
    "open_app": "Sto aprendo, un attimo.",
    "open_website": "Sto aprendo, un attimo.",
    "browser_control": "Sto aprendo, un attimo.",
    "web_search": "Un attimo, cerco.",
    "read_active_page": "Un attimo, guardo la pagina.",
    "capture_and_analyze_screen": "Un attimo, guardo lo schermo.",
    "weather_report": "Un attimo, controllo il meteo.",
}
_DEFAULT_FILLER = "Un attimo, controllo."

log = logging.getLogger(__name__)


def enabled() -> bool:
    return os.environ.get("JARVIS_TOOL_FILLER", "1") != "0"


def filler_phrase(tool_name: str) -> str:
    return _FILLERS.get(tool_name, _DEFAULT_FILLER)


async def run_tool_with_filler(
    live,
    fc,
    execute: Callable[[], Awaitable],
    *,
    make_error: Callable[[object, str], object],
    after_s: float = FILLER_AFTER_S,
    timeout_s: float = TOOL_TIMEOUT_S,
    on_event: Callable[[str], None] | None = None,
):
    """Run `execute()`; speak a filler after `after_s`, cancel with an error after `timeout_s`."""
    name = str(getattr(fc, "name", "") or "")
    task = asyncio.ensure_future(execute())
    started = time.perf_counter()
    done, _ = await asyncio.wait({task}, timeout=after_s)
    if done:
        return task.result()

    if on_event:
        on_event(f"[FILLER] {name} still running after {after_s:.1f}s")
    speak = getattr(live, "speak_private_local", None)
    if callable(speak):
        asyncio.ensure_future(_speak_quietly(speak, filler_phrase(name)))

    from core.tool_router import is_link_search_request

    if name in NO_TIMEOUT_TOOLS or (
        name == "web_search"
        and is_link_search_request(getattr(live, "_last_user_text", ""))
    ):
        return await task

    done, _ = await asyncio.wait({task}, timeout=max(timeout_s - after_s, 0.0))
    if done:
        return task.result()

    task.cancel()
    elapsed = time.perf_counter() - started
    if on_event:
        on_event(f"[FILLER] {name} timed out after {elapsed:.1f}s")
    return make_error(fc, TIMEOUT_MESSAGE)


async def _speak_quietly(speak: Callable[[str], None], phrase: str) -> None:
    try:
        await asyncio.to_thread(speak, phrase)
    except Exception as exc:  # silent mode, missing TTS or audio device must never break the tool turn
        log.debug("Filler not spoken: %s", exc)
