import json
import sys

from plugins import mcp_gateway

FAKE_SERVER = r"""
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    m = msg["method"]
    if m == "initialize":
        res = {"protocolVersion": "2025-11-25", "capabilities": {}, "serverInfo": {"name": "f", "version": "1"}}
    elif m == "tools/list":
        res = {"tools": [{"name": "echo", "description": "d", "inputSchema": {"type": "object"}}, {"name": "secret", "description": "d", "inputSchema": {"type": "object"}}]}
    else:
        res = {"content": [{"type": "text", "text": "echo:" + json.dumps(msg["params"]["arguments"])}]}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}), flush=True)
"""


def _setup(tmp_path, monkeypatch):
    script = tmp_path / "fake_mcp.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    config = tmp_path / "mcp_servers.json"
    config.write_text(
        json.dumps(
            {
                "servers": {
                    "fake": {
                        "enabled": True,
                        "command": [sys.executable, str(script)],
                        "allowed_tools": ["echo"],
                        "timeout_seconds": 10,
                    },
                    "off": {"enabled": False, "command": ["x"], "allowed_tools": ["a"]},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mcp_gateway, "CONFIG_PATH", config)
    monkeypatch.setattr(mcp_gateway, "_clients", {})


def test_list_shows_only_enabled_servers(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    result = mcp_gateway.run({"action": "list"})
    assert "fake: echo" in result
    assert "off" not in result


def test_call_allowed_tool_and_block_others(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    try:
        ok = mcp_gateway.run(
            {"action": "call", "server": "fake", "tool": "echo", "arguments_json": '{"a": 1}'}
        )
        assert ok == 'echo:{"a": 1}'
        blocked = mcp_gateway.run({"action": "call", "server": "fake", "tool": "secret"})
        assert "allowlist" in blocked
        disabled = mcp_gateway.run({"action": "call", "server": "off", "tool": "a"})
        assert "not configured" in disabled
    finally:
        for client in mcp_gateway._clients.values():
            client.stop()
