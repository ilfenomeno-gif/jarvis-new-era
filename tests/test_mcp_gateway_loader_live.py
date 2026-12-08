"""Live REA sequence through the real plugin loader (the path the app uses)."""

import json
import os
from pathlib import Path

import pytest

from core.plugin_loader import discover_plugins

pytestmark = pytest.mark.live

TARGET = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "where.exe"
ROOT = Path(__file__).resolve().parent.parent


def test_rea_sequence_through_real_loader(tmp_path):
    if os.environ.get("JARVIS_LIVE_TESTS") != "1":
        pytest.skip("Set JARVIS_LIVE_TESTS=1 to run against a real REA/Ghidra install.")
    if not os.environ.get("GHIDRA_INSTALL_DIR") or not TARGET.exists():
        pytest.skip("GHIDRA_INSTALL_DIR and a target binary are required.")
    from plugins import mcp_gateway

    if "rea" not in mcp_gateway._load_servers():
        pytest.skip("Server 'rea' is not enabled in config/mcp_servers.json.")

    registry = discover_plugins(ROOT / "plugins", set(), cache_path=tmp_path / "plugin_cache.json")
    rec = registry._plugins["mcp_gateway"]
    assert rec.sandboxed is False, "mcp_gateway runs in a per-call scrubbed subprocess: session and env are lost"

    def call(params):
        return registry.run("mcp_gateway", params)

    def tool(name, args):
        return call({"action": "call", "server": "rea", "tool": name, "arguments_json": json.dumps(args)})

    try:
        opened = tool("open_binary", {"path": str(TARGET)})
        assert "GHIDRA" not in opened.upper() or "install" not in opened.lower(), f"environment lost: {opened[:300]}"
        assert "target_unavailable" not in opened and "provider_unavailable" not in opened, opened[:300]
        overview = tool("binary_overview", {})
        assert "no binary" not in overview.lower() and "target_unavailable" not in overview, (
            f"session lost between calls: {overview[:300]}"
        )
        assert "where.exe" in overview, overview[:300]
        assert "rea: running" in call({"action": "status"}), "status does not show rea running"
        assert "Sir, MCP call failed" not in tool("close_binary", {})
    finally:
        call({"action": "close"})
