from __future__ import annotations

import json

import pytest

from plugins import _agent_llm as llm
from plugins import subagents

KEY = "or-test-1234567890"


@pytest.fixture
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(llm, "_sleep", waited.append)
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    return waited


def _http(seen, responses):
    def http(method, url, headers, data, timeout):
        seen.append({"url": url, "headers": headers, "body": json.loads(data)})
        status, payload = responses[min(len(seen) - 1, len(responses) - 1)]
        return status, json.dumps(payload).encode()

    return http


def _ok(message):
    return 200, {"choices": [{"message": message}]}


def test_text_reply_and_request_shape(sleeps):
    seen = []
    provider = llm.build_provider("openrouter", {}, http=_http(seen, [_ok({"content": "pong"})]))
    assert provider.chat([{"role": "user", "content": "ping"}]) == "pong"
    assert seen[0]["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert seen[0]["body"]["model"] == "minimax/minimax-m2.5:free"


def test_native_tool_calls(sleeps):
    message = {"content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "fs_sandbox.read", "arguments": '{"path": "a.md"}'}}]}
    provider = llm.build_provider("openrouter", {}, http=_http([], [_ok(message)]))
    assert subagents._extract_json(provider.chat([])) == {"tool": "fs_sandbox.read", "args": {"path": "a.md"}}


def test_rate_limit_429_is_retried(sleeps):
    seen = []
    provider = llm.build_provider(
        "openrouter", {}, http=_http(seen, [(429, {"error": "rate limited"}), _ok({"content": "ok"})])
    )
    assert provider.chat([]) == "ok"
    assert len(seen) == 2 and len(sleeps) == 1


def test_persistent_429_fails_clearly_without_key(sleeps):
    provider = llm.build_provider("openrouter", {}, http=_http([], [(429, {"error": KEY})]))
    with pytest.raises(llm.ProviderError) as exc:
        provider.chat([])
    assert "HTTP 429" in str(exc.value) and KEY not in str(exc.value)


def test_missing_key_means_no_provider(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert llm.build_provider("openrouter", {}) is None


def test_selectable_via_config_with_model_override(sleeps):
    seen = []
    config = {"default_provider": "openrouter", "model": "google/gemma-4-31b-it:free"}
    factory = lambda n, c, model=None: llm.build_provider(n, c, http=_http(seen, [_ok({"content": "x"})]), model=model)  # noqa: E731
    llm.provider_for_role("reviewer", config, factory).chat([])
    assert seen[0]["url"].startswith("https://openrouter.ai/")
    assert seen[0]["body"]["model"] == "google/gemma-4-31b-it:free"
