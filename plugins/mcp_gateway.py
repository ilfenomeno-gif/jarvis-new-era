"""Generic MCP gateway plugin.

Calls tools of external MCP stdio servers declared in config/mcp_servers.json.
Safety model: a server is usable only if enabled, and only the tools listed in
its "allowed_tools" can be called. Secrets are never stored in the config: the
server process inherits the JARVIS environment (e.g. GITHUB_TOKEN).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from plugins._gev_mcp_client import McpClientError, McpStdioClient

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "mcp_servers.json"
_MAX_RESULT_CHARS = 6000

PLUGIN = {
    "name": "mcp_gateway",
    "description": (
        "Use tools exposed by external MCP servers configured by the user "
        "(e.g. GitHub, browser automation). action='list' shows configured "
        "servers and their allowed tools; action='call' runs one allowed tool. "
        "Do NOT use for n8n workflows (use n8n_bridge) or for the GEV tools."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "'list' or 'call'"},
            "server": {"type": "STRING", "description": "Server name from config"},
            "tool": {"type": "STRING", "description": "Tool name (for 'call')"},
            "arguments_json": {
                "type": "STRING",
                "description": "JSON object with the tool arguments (for 'call')",
            },
        },
        "required": ["action"],
    },
}

_clients: dict[str, McpStdioClient] = {}
_lock = threading.Lock()


def _load_servers() -> dict[str, dict]:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    servers = data.get("servers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return {}
    return {
        name: cfg
        for name, cfg in servers.items()
        if isinstance(cfg, dict)
        and cfg.get("enabled") is True
        and isinstance(cfg.get("command"), list)
        and cfg["command"]
        and all(isinstance(part, str) for part in cfg["command"])
    }


def _client_for(name: str, cfg: dict, logger) -> McpStdioClient:
    with _lock:
        client = _clients.get(name)
        if client is None or not client.is_running:
            client = McpStdioClient(
                list(cfg["command"]),
                BASE_DIR,
                logger,
                request_timeout=float(cfg.get("timeout_seconds", 60)),
            )
            client.start()
            _clients[name] = client
        return client


def _format(result: dict) -> str:
    parts = [
        entry["text"]
        for entry in result.get("content", [])
        if isinstance(entry, dict) and isinstance(entry.get("text"), str)
    ]
    text = "\n".join(parts) or json.dumps(result, ensure_ascii=False)
    return text[:_MAX_RESULT_CHARS]


def run(parameters: dict, player=None, session_memory=None) -> str:
    def log(message: str) -> None:
        if player:
            try:
                player.write_log(f"JARVIS: {message}")
            except Exception:
                pass

    try:
        servers = _load_servers()
        action = str(parameters.get("action", "")).strip().lower()
        if action == "list":
            if not servers:
                return "Sir, no MCP server is enabled in config/mcp_servers.json."
            return "; ".join(
                f"{name}: {', '.join(cfg.get('allowed_tools', [])) or 'no allowed tools'}"
                for name, cfg in servers.items()
            )
        if action != "call":
            return "Sir, mcp_gateway supports only 'list' and 'call'."

        name = str(parameters.get("server", "")).strip()
        tool = str(parameters.get("tool", "")).strip()
        cfg = servers.get(name)
        if cfg is None:
            return f"Sir, MCP server '{name}' is not configured or not enabled."
        if tool not in (cfg.get("allowed_tools") or []):
            return f"Sir, tool '{tool}' is not in the allowlist of server '{name}'."
        raw_args = parameters.get("arguments_json") or "{}"
        arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        if not isinstance(arguments, dict):
            return "Sir, arguments_json must be a JSON object."

        client = _client_for(name, cfg, log)
        known = {t.get("name") for t in client.tools}
        if tool not in known:
            return f"Sir, server '{name}' does not expose tool '{tool}'."
        result = _format(client.call_tool(tool, arguments))
        log(f"MCP {name}.{tool} completed")
        return result
    except json.JSONDecodeError:
        return "Sir, arguments_json is not valid JSON."
    except (McpClientError, TimeoutError, OSError) as exc:
        return f"Sir, MCP call failed: {exc}"
    except Exception as exc:
        return f"Sir, mcp_gateway failed: {exc}"
