from __future__ import annotations

import json

import pytest

from plugins import _agent_llm as llm
from plugins import subagents


def _http(seen, message):
    def http(method, url, headers, data, timeout):
        seen.append({"url": url, "headers": headers, "body": json.loads(data)})
        return 200, json.dumps({"choices": [{"message": message}]}).encode()

    return http


def test_text_reply_and_default_key(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    seen = []
    provider = llm.build_provider("ollama", {}, http=_http(seen, {"content": "pong"}))
    assert provider is not None
    assert provider.chat([{"role": "user", "content": "ping"}]) == "pong"
    assert seen[0]["url"] == "http://localhost:11434/v1/chat/completions"
    assert seen[0]["headers"]["Authorization"] == "Bearer ollama"
    assert seen[0]["body"]["model"] == "qwen3"


def test_env_key_overrides_default(monkeypatch):
    monkeypatch.setenv("OLLAMA_API_KEY", "custom-key")
    seen = []
    llm.build_provider("ollama", {}, http=_http(seen, {"content": "x"})).chat([])
    assert seen[0]["headers"]["Authorization"] == "Bearer custom-key"


def test_native_tool_calls(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    message = {"content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "web_research.search", "arguments": '{"query": "x"}'}}]}
    provider = llm.build_provider("ollama", {}, http=_http([], message))
    assert subagents._extract_json(provider.chat([])) == {"tool": "web_research.search", "args": {"query": "x"}}


def test_unreachable_server_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)

    def http(*args):
        raise ConnectionRefusedError()

    with pytest.raises(llm.ProviderError, match="provider 'ollama' unreachable: ConnectionRefusedError"):
        llm.build_provider("ollama", {}, http=http).chat([])


def test_other_providers_still_require_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert llm.build_provider("gemini", {}) is None
