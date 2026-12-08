import json
import os

import pytest

from plugins import web_research as wr


def _fake_http(status=200, body=b"", ctype="application/json", capture=None):
    def fake(method, url, headers, payload, timeout):
        if capture is not None:
            capture.update(method=method, url=url, headers=headers, payload=payload, timeout=timeout)
        return status, ctype, body

    return fake


def test_search_without_key_is_not_configured_and_makes_no_call(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    def boom(*args, **kwargs):
        raise AssertionError("network must not be touched")

    monkeypatch.setattr(wr, "_http_request", boom)
    result = json.loads(wr.run({"action": "search", "query": "x"}))
    assert result["ok"] is False and result["configured"] is False
    assert "not configured" in result["error"]


def test_search_normalises_results(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    seen = {}
    body = json.dumps(
        {
            "results": [
                {"title": "T", "url": "https://a.example/x", "content": "S" * 1000, "published_date": "2026-01-02"},
                {"title": "no url"},
                {"title": "U", "url": "https://b.example"},
            ]
        }
    ).encode()
    monkeypatch.setattr(wr, "_http_request", _fake_http(body=body, capture=seen))
    result = wr.search("jarvis", max_results=99, topic="bogus")
    assert result["ok"] and [r["url"] for r in result["results"]] == ["https://a.example/x", "https://b.example"]
    assert len(result["results"][0]["snippet"]) == 600
    assert result["results"][0]["date"] == "2026-01-02" and result["results"][1]["date"] is None
    sent = json.loads(seen["payload"])
    assert sent["max_results"] == 10 and sent["topic"] == "general"
    assert seen["headers"]["Authorization"] == "Bearer tvly-test"
    assert seen["url"] == wr.TAVILY_URL and seen["timeout"] == wr._TIMEOUT_SECONDS


def test_search_http_error_is_structured_and_hides_key(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-secret")
    monkeypatch.setattr(wr, "_http_request", _fake_http(status=401, body=b"nope"))
    result = wr.search("q")
    assert result["ok"] is False and "401" in result["error"]
    assert "tvly-secret" not in json.dumps(result)


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://example.com", "http://user:pw@example.com", "http://127.0.0.1/", "http://[::1]/", "http://10.0.0.5/"],
)
def test_fetch_refuses_unsafe_urls(monkeypatch, url):
    monkeypatch.setattr(wr, "_http_request", lambda *a, **k: pytest.fail("must not fetch"))
    result = wr.fetch(url)
    assert result["ok"] is False


def test_fetch_extracts_text_and_truncates(monkeypatch):
    monkeypatch.setattr(wr.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", ("93.184.216.34", port))])
    html = b"<html><head><title>x</title><script>bad()</script></head><body><h1>Hi</h1><p>" + b"word " * 500 + b"</p></body></html>"
    monkeypatch.setattr(wr, "_http_request", _fake_http(body=html, ctype="text/html"))
    result = wr.fetch("https://example.com/page", max_chars=300)
    assert result["ok"] and result["content"].startswith("Hi") and "bad()" not in result["content"]
    assert result["truncated"] and len(result["content"]) <= 300


def test_fetch_blocks_hostname_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(wr.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", ("192.168.1.10", port))])
    assert wr.fetch("https://innocent.example/")["ok"] is False


def test_run_rejects_unknown_action():
    assert json.loads(wr.run({"action": "crawl"}))["ok"] is False


@pytest.mark.live
def test_live_search():
    if os.environ.get("JARVIS_LIVE_TESTS") != "1" or not os.environ.get("TAVILY_API_KEY"):
        pytest.skip("Set JARVIS_LIVE_TESTS=1 and TAVILY_API_KEY to run against Tavily.")
    result = wr.search("Python programming language", max_results=2)
    assert result["ok"] and result["results"] and result["results"][0]["url"].startswith("http")
