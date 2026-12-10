"""chrome_reader: list_pages -> take_snapshot in one mocked call."""
from __future__ import annotations

import json

from core import tool_slim
from plugins import chrome_reader


class FakeGateway:
    def __init__(self, listing, snapshot="uid=1 heading 'Hello'", snapshot_fails_with_page_id=False):
        self.listing, self.snapshot = listing, snapshot
        self.fail_with_id = snapshot_fails_with_page_id
        self.calls = []

    def run(self, params):
        self.calls.append(params)
        assert params["server"] == "chrome-devtools"
        if params["tool"] == "list_pages":
            return self.listing
        if self.fail_with_id and "pageId" in params["arguments_json"]:
            return "Sir, MCP call failed: unknown argument pageId"
        return self.snapshot


def use(monkeypatch, gateway):
    monkeypatch.setattr(chrome_reader, "_gateway", lambda: gateway)
    return gateway


def test_lists_pages_then_snapshots_first_numbered_page(monkeypatch):
    gw = use(monkeypatch, FakeGateway("## Pages\n1: https://example.org/\n2: https://other.org/"))
    assert chrome_reader.run({"action": "read_active_page"}) == "uid=1 heading 'Hello'"
    assert [c["tool"] for c in gw.calls] == ["list_pages", "take_snapshot"]
    assert gw.calls[0]["arguments_json"] == "{}"
    assert json.loads(gw.calls[1]["arguments_json"]) == {"pageId": 1}


def test_prefers_selected_page_and_page_index(monkeypatch):
    listing = "0: about:blank\n1: https://a.org [selected]\n2: https://b.org"
    gw = use(monkeypatch, FakeGateway(listing))
    chrome_reader.run({})
    assert json.loads(gw.calls[-1]["arguments_json"]) == {"pageId": 1}
    chrome_reader.run({"page_index": 2})
    assert json.loads(gw.calls[-1]["arguments_json"]) == {"pageId": 2}


def test_retries_snapshot_without_page_id_on_older_servers(monkeypatch):
    gw = use(monkeypatch, FakeGateway("1: https://a.org", snapshot_fails_with_page_id=True))
    assert chrome_reader.run({}) == "uid=1 heading 'Hello'"
    assert gw.calls[-1]["arguments_json"] == "{}"


def test_reports_errors_without_raising(monkeypatch):
    use(monkeypatch, FakeGateway("Sir, MCP call failed: connection refused"))
    assert json.loads(chrome_reader.run({}))["ok"] is False
    gw = use(monkeypatch, FakeGateway("## Pages\n(none)"))
    out = json.loads(chrome_reader.run({}))
    assert not out["ok"] and "remote-debugging-port" in out["error"]
    assert [c["tool"] for c in gw.calls] == ["list_pages"]
    assert not json.loads(chrome_reader.run({"action": "nope"}))["ok"]


def test_gemini_can_see_the_tool():
    assert "chrome_reader" in tool_slim.KEEP_TOOLS
    import main

    assert "chrome_reader" in main.SCREEN_POLICY and "read_active_page" in main.SCREEN_POLICY
