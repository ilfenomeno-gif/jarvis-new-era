import json
import os
from pathlib import Path

import pytest

from plugins import mcp_gateway

pytestmark = pytest.mark.live

TARGET = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "where.exe"


def _call(tool: str, arguments: dict) -> str:
    return mcp_gateway.run(
        {
            "action": "call",
            "server": "rea",
            "tool": tool,
            "arguments_json": json.dumps(arguments),
        }
    )


def test_rea_stateful_sequence_in_single_process():
    if os.environ.get("JARVIS_LIVE_TESTS") != "1":
        pytest.skip("Set JARVIS_LIVE_TESTS=1 to run against a real REA/Ghidra install.")
    if not os.environ.get("GHIDRA_INSTALL_DIR") or not TARGET.exists():
        pytest.skip("GHIDRA_INSTALL_DIR and a target binary are required.")
    if "rea" not in mcp_gateway._load_servers():
        pytest.skip("Server 'rea' is not enabled in config/mcp_servers.json.")

    try:
        assert '"format":"pe"' in _call("open_binary", {"path": str(TARGET)})
        assert "where.exe" in _call("binary_overview", {})
        assert "rea: running" in mcp_gateway.run({"action": "status"})
        assert "Sir, MCP call failed" not in _call("close_binary", {})
    finally:
        mcp_gateway.close_all()
