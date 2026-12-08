"""DeepSeek sub-agent provider: mocked HTTP by default, live test opt-in."""

import json
import os

import pytest

from plugins import _agent_llm as llm


def _ok_http(captured):
    def http(method, url, headers, body, timeout):
        captured.update(method=method, url=url, headers=headers, body=json.loads(body))
        return 200, json.dumps({"choices": [{"message": {"content": "pong"}}]}).encode()

    return http


def test_disabled_without_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert llm.build_provider("deepseek", {}) is None


def test_unknown_provider_is_none():
    assert llm.build_provider("nope", {}) is None


def test_request_shape_and_bearer(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234567890")
    seen = {}
    provider = llm.build_provider("deepseek", {}, http=_ok_http(seen))
    assert provider.chat([{"role": "user", "content": "ping"}]) == "pong"
    assert seen["url"] == "https://api.deepseek.com/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer sk-test-1234567890"
    assert seen["body"]["model"] == "deepseek-flash"


def test_model_override_and_role_mapping(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234567890")
    config = {"roles": {"reviewer": {"provider": "deepseek", "model": "deepseek-v4-pro"}}}
    seen = {}
    factory = lambda name, cfg, model=None: llm.build_provider(name, cfg, http=_ok_http(seen), model=model)  # noqa: E731
    llm.provider_for_role("reviewer", config, factory).chat([])
    assert seen["body"]["model"] == "deepseek-v4-pro"
    llm.provider_for_role("researcher", config, factory).chat([])
    assert seen["body"]["model"] == "deepseek-flash"


def test_errors_never_leak_key(monkeypatch):
    key = "sk-secret-abcdefgh"
    monkeypatch.setenv("DEEPSEEK_API_KEY", key)
    provider = llm.build_provider("deepseek", {}, http=lambda *a: (401, key.encode()))
    with pytest.raises(llm.ProviderError) as exc:
        provider.chat([])
    assert key not in str(exc.value)


def test_bad_payload_raises_provider_error(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234567890")
    provider = llm.build_provider("deepseek", {}, http=lambda *a: (200, b"{}"))
    with pytest.raises(llm.ProviderError):
        provider.chat([])


@pytest.mark.live
def test_live_deepseek():
    if os.environ.get("JARVIS_LIVE_TESTS") != "1" or not os.environ.get("DEEPSEEK_API_KEY"):
        pytest.skip("needs JARVIS_LIVE_TESTS=1 and DEEPSEEK_API_KEY")
    provider = llm.build_provider("deepseek", {})
    assert provider.chat([{"role": "user", "content": "Reply with the word ok."}], max_tokens=16)
