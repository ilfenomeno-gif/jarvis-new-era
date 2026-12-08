from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from runtime import tool_filler


def _err(fc, message):
    return {"name": fc.name, "error": message}


def _run(coro):
    return asyncio.run(coro)


def _live(spoken):
    return SimpleNamespace(speak_private_local=lambda text: spoken.append(text))


def test_fast_tool_gets_no_filler():
    spoken = []

    async def tool():
        return "ok"

    result = _run(tool_filler.run_tool_with_filler(
        _live(spoken), SimpleNamespace(name="weather_report"), tool, make_error=_err, after_s=0.2, timeout_s=1.0,
    ))
    assert result == "ok" and spoken == []


def test_slow_tool_speaks_filler_then_returns_result():
    spoken, events = [], []

    async def tool():
        await asyncio.sleep(0.4)
        return "done"

    async def scenario():
        result = await tool_filler.run_tool_with_filler(
            _live(spoken), SimpleNamespace(name="web_search"), tool, make_error=_err,
            after_s=0.1, timeout_s=2.0, on_event=events.append,
        )
        await asyncio.sleep(0.1)
        return result

    assert _run(scenario()) == "done"
    assert spoken == [tool_filler.filler_phrase("web_search")]
    assert any("still running" in e for e in events)


def test_tool_over_timeout_is_cancelled_with_error():
    cancelled = []

    async def tool():
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def scenario():
        result = await tool_filler.run_tool_with_filler(
            _live([]), SimpleNamespace(name="read_active_page"), tool, make_error=_err, after_s=0.05, timeout_s=0.2,
        )
        await asyncio.sleep(0.05)
        return result

    result = _run(scenario())
    assert result == {"name": "read_active_page", "error": tool_filler.TIMEOUT_MESSAGE}
    assert cancelled == [True]


def test_long_running_tools_are_never_cut():
    async def tool():
        await asyncio.sleep(0.3)
        return "research"

    result = _run(tool_filler.run_tool_with_filler(
        _live([]), SimpleNamespace(name="research_agent"), tool, make_error=_err, after_s=0.05, timeout_s=0.1,
    ))
    assert result == "research"


@pytest.mark.parametrize("name", ["capture_and_analyze_screen", "web_search"])
def test_long_search_or_vision_result_is_not_replaced_by_filler_timeout(name):
    events = []

    async def vision():
        await asyncio.sleep(0.2)
        return "Sul lato sinistro è visibile Jarvis."

    live = _live([])
    live._last_user_text = "Dammi il link ufficiale di Python"
    result = _run(tool_filler.run_tool_with_filler(
        live, SimpleNamespace(name=name), vision,
        make_error=_err, after_s=0.01, timeout_s=0.05, on_event=events.append,
    ))

    assert result == "Sul lato sinistro è visibile Jarvis."
    assert not any("timed out" in event for event in events)


def test_filler_failure_does_not_break_tool():
    def boom(_text):
        raise RuntimeError("silent mode")

    async def tool():
        await asyncio.sleep(0.2)
        return "ok"

    result = _run(tool_filler.run_tool_with_filler(
        SimpleNamespace(speak_private_local=boom), SimpleNamespace(name="x"), tool,
        make_error=_err, after_s=0.05, timeout_s=1.0,
    ))
    assert result == "ok"


def test_flag_disables(monkeypatch):
    monkeypatch.setenv("JARVIS_TOOL_FILLER", "0")
    assert not tool_filler.enabled()
    monkeypatch.delenv("JARVIS_TOOL_FILLER")
    assert tool_filler.enabled()
