"""P0 rate-limit handling: Live 429 backoff and web_search without DDG fallback on quota."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from actions import web_search
from runtime import live_session


def _live():
    return SimpleNamespace(
        _thinking_enabled=False,
        _enhanced_live=False,
        _resume_handle=None,
        _conn_backoff=3,
        ui=SimpleNamespace(write_log=lambda _m: None),
    )


def test_quota_backoff_sequence_is_exponential_with_bounded_jitter():
    assert [live_session.quota_backoff_delay(i, rng=lambda: 0.0) for i in range(4)] == [1, 2, 4, 8]
    assert live_session.quota_backoff_delay(2, rng=lambda: 1.0) == 5.0
    assert live_session.quota_backoff_delay(20, rng=lambda: 0.0) == 30


def test_429_connection_error_backs_off_and_logs_quota(monkeypatch):
    logs: list[str] = []
    monkeypatch.setattr(
        "runtime.live_session._main",
        lambda: SimpleNamespace(
            _is_reconnect_signal=lambda _e: False,
            _keep_context_of=lambda _e: True,
            _live_log=lambda msg, *_a, **_k: logs.append(msg),
        ),
    )
    monkeypatch.setattr(live_session, "quota_backoff_delay", lambda attempt, rng=None: float(2**attempt))
    live = _live()
    err = RuntimeError("429 RESOURCE_EXHAUSTED: quota")
    delays = []
    for _ in range(3):
        assert asyncio.run(live_session._handle_connection_error(live, err, resumed_with=False)) is False
        delays.append(live._conn_backoff)
    assert delays == [1.0, 2.0, 4.0]
    assert sum("[QUOTA] 429 hit, backing off" in m for m in logs) == 3


def test_search_returns_rate_limit_without_ddg_when_grounding_blocked(monkeypatch):
    monkeypatch.setattr(web_search, "_gemini_available", lambda: False)

    def _no_ddg(*_a, **_k):
        raise AssertionError("DDG must not be used as a quota fallback")

    monkeypatch.setattr(web_search, "_ddg_search", _no_ddg)
    result = web_search.search_web_structured("meteo Roma")
    assert result["error"] == web_search.RATE_LIMIT_MESSAGE
    assert web_search._search("meteo Roma") == web_search.RATE_LIMIT_MESSAGE
    assert web_search._research("x") == web_search.RATE_LIMIT_MESSAGE


def test_search_still_falls_back_to_ddg_on_non_quota_failure(monkeypatch):
    monkeypatch.setattr(web_search, "_gemini_available", lambda: True)
    monkeypatch.setattr(web_search, "_gemini_search_with_sources", lambda _q: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(
        web_search, "_ddg_search", lambda _q, max_results=6: [{"title": "t", "href": "https://example.com/a", "body": "b"}]
    )
    result = web_search.search_web_structured("x")
    assert result["provider"] == "ddg"
