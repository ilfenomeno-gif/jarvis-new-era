"""Gemini (OpenAI-compatible endpoint) as a sub-agent provider: mocked HTTP, live opt-in."""

import json
import os

import pytest

from plugins import _agent_llm as llm
from plugins import subagents


def _http(captured, status=200, payload=None):
    body = payload if payload is not None else {"choices": [{"message": {"content": "pong"}}]}

    def http(method, url, headers, data, timeout):
        captured.update(url=url, headers=headers, body=json.loads(data))
        return status, json.dumps(body).encode()

    return http


def test_disabled_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert llm.build_provider("gemini", {}) is None


def test_request_shape(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    seen = {}
    provider = llm.build_provider("gemini", {}, http=_http(seen))
    assert provider.chat([{"role": "user", "content": "ping"}]) == "pong"
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer g-test-1234567890"
    assert seen["body"]["model"] == "gemini-4-hydrogen"


def test_http_error_does_not_leak_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-secret-abcdefgh")
    provider = llm.build_provider("gemini", {}, http=lambda *a: (403, b"g-secret-abcdefgh"))
    with pytest.raises(llm.ProviderError) as exc:
        provider.chat([])
    assert "g-secret-abcdefgh" not in str(exc.value)


def _chat_with(monkeypatch, message):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    payload = {"choices": [{"message": message}]}
    return llm.build_provider("gemini", {}, http=_http({}, payload=payload)).chat([])


def test_native_tool_calls_become_supervisor_json(monkeypatch):
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "1", "type": "function", "function": {
            "name": "web_research.search", "arguments": '{"query": "rome weather"}'}}],
    }
    out = _chat_with(monkeypatch, message)
    assert subagents._extract_json(out) == {"tool": "web_research.search", "args": {"query": "rome weather"}}


def test_markdown_fenced_json_is_extractable(monkeypatch):
    fenced = '```json\n{"tool": "fs_sandbox.write", "args": {"path": "a.txt"}}\n```'
    out = _chat_with(monkeypatch, {"content": fenced})
    assert subagents._extract_json(out) == {"tool": "fs_sandbox.write", "args": {"path": "a.txt"}}


def test_content_parts_and_empty_message(monkeypatch):
    assert _chat_with(monkeypatch, {"content": [{"type": "text", "text": "hi"}]}) == "hi"
    assert _chat_with(monkeypatch, {"content": None}) == ""


def test_default_stays_deepseek_and_role_mapping(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234567890")
    seen = {}
    factory = lambda n, c, model=None: llm.build_provider(n, c, http=_http(seen), model=model)  # noqa: E731
    llm.provider_for_role("researcher", {}, factory).chat([])
    assert seen["url"].startswith("https://api.deepseek.com")
    config = {"roles": {"reviewer": {"provider": "gemini"}}}
    llm.provider_for_role("reviewer", config, factory).chat([])
    assert "generativelanguage.googleapis.com" in seen["url"]


def test_model_override_global_and_per_role(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234567890")
    seen = {}
    factory = lambda n, c, model=None: llm.build_provider(n, c, http=_http(seen), model=model)  # noqa: E731
    config = {
        "default_provider": "gemini",
        "model": "gemini-3.5-flash",
        "roles": {
            "reviewer": {"model": "gemini-role-model"},
            "researcher": {"provider": "deepseek"},
        },
    }
    llm.provider_for_role("implementer", config, factory).chat([])
    assert seen["body"]["model"] == "gemini-3.5-flash"
    llm.provider_for_role("reviewer", config, factory).chat([])
    assert seen["body"]["model"] == "gemini-role-model"
    llm.provider_for_role("researcher", config, factory).chat([])
    assert seen["body"]["model"] == llm.PRESETS["deepseek"]["model"]


def test_supervisor_json_tool_call_over_gemini(tmp_path, monkeypatch):
    """The supervisor reads tool calls as JSON text, so Gemini plain chat replies suffice."""
    from plugins.fs_sandbox import FsSandbox

    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    root = tmp_path / "workspace"
    root.mkdir()
    replies = [
        {"choices": [{"message": {"content": json.dumps({"tool": "fs_sandbox.write_file", "args": {"path": "a.txt", "content": "hi"}})}}]},
        {"choices": [{"message": {"content": "## Files\n- a.txt\n## Assumptions\n- none\n"}}]},
    ]

    def http(method, url, headers, data, timeout):
        return 200, json.dumps(replies.pop(0)).encode()

    sup = subagents.Supervisor(
        sandbox=FsSandbox(allowed_roots=[str(root)], config_path=tmp_path / "none.json"),
        config={"default_provider": "gemini"},
        provider_factory=lambda n, c, model=None: llm.build_provider(n, c, http=http, model=model),
    )
    out = sup.delegate("implementer", "write", project="p")
    assert out["ok"] and next((root / "Projects").glob("*_p")).joinpath("a.txt").read_text() == "hi"

def _sequence(statuses, calls):
    ok = json.dumps({"choices": [{"message": {"content": "pong"}}]}).encode()

    def http(method, url, headers, data, timeout):
        calls.append(1)
        status = statuses[min(len(calls) - 1, len(statuses) - 1)]
        return status, ok if status == 200 else b"upstream busy"

    return http


@pytest.fixture
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(llm, "_sleep", waited.append)
    monkeypatch.setenv("GEMINI_API_KEY", "g-secret-abcdefgh")
    return waited


def test_retry_on_503_then_success(sleeps):
    calls = []
    provider = llm.build_provider("gemini", {}, http=_sequence([503, 200], calls))
    assert provider.chat([]) == "pong"
    assert len(calls) == 2 and len(sleeps) == 1 and 1.0 <= sleeps[0] < 1.3


def test_no_retry_on_400(sleeps):
    calls = []
    provider = llm.build_provider("gemini", {}, http=_sequence([400], calls))
    with pytest.raises(llm.ProviderError, match="HTTP 400"):
        provider.chat([])
    assert len(calls) == 1 and sleeps == []


def test_all_attempts_fail_with_clear_error(sleeps):
    calls = []
    provider = llm.build_provider("gemini", {}, http=_sequence([503], calls))
    with pytest.raises(llm.ProviderError) as exc:
        provider.chat([])
    assert "HTTP 503" in str(exc.value) and "g-secret-abcdefgh" not in str(exc.value)
    assert len(calls) == 5 and len(sleeps) == 4
    assert [int(s) for s in sleeps] == [1, 2, 4, 8]


def test_timeout_is_not_retried_and_error_is_clear(sleeps):
    calls = []

    def http(method, url, headers, data, timeout):
        calls.append(timeout)
        raise TimeoutError("timed out")

    provider = llm.build_provider("gemini", {}, http=http)
    with pytest.raises(llm.ProviderError) as exc:
        provider.chat([])
    assert str(exc.value) == "provider 'gemini' unreachable: TimeoutError"
    assert calls == [120.0] and sleeps == []


def test_timeout_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-1234567890")
    seen = []

    def http(method, url, headers, data, timeout):
        seen.append(timeout)
        return 200, b'{"choices": [{"message": {"content": "ok"}}]}'

    llm.build_provider("gemini", {"timeout": 300}, http=http).chat([])
    llm.build_provider("gemini", {"timeout": "bad"}, http=http).chat([])
    assert seen == [300.0, 120.0]


def test_retry_on_429(sleeps):
    calls = []
    provider = llm.build_provider("gemini", {}, http=_sequence([429, 200], calls))
    assert provider.chat([]) == "pong" and len(calls) == 2

@pytest.mark.live
def test_live_gemini():
    if os.environ.get("JARVIS_LIVE_TESTS") != "1" or not os.environ.get("GEMINI_API_KEY"):
        pytest.skip("needs JARVIS_LIVE_TESTS=1 and GEMINI_API_KEY")
    provider = llm.build_provider("gemini", {})
    assert provider.chat([{"role": "user", "content": "Reply with the word ok."}], max_tokens=64)
