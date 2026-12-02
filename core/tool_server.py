"""Local HTTP tool endpoint for n8n → JARVIS VII calls.

SECURITY
    * Binds to 127.0.0.1 ONLY — never 0.0.0.0.
    * Validates Host header against loopback port (DNS rebinding defence).
    * Validates X-JARVIS-TOKEN using constant-time hmac.compare_digest.
    * Caches ActionRegistry discovery at startup instead of per-request AST scans.
    * Exposes only read/write actions without destructive capabilities.
"""
from __future__ import annotations

import contextlib
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from core.action_loader import ActionRegistry, discover_actions
from core.jarvis_runtime import get_runtime
from core.mcp_server import to_json_schema

BASE_DIR = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_TOOL_SERVER_PORT", "8767"))
TOKEN_SECRET_NAME = "n8n:tool_token"
_MAX_BODY = 64_000

_CACHE_LOCK = threading.Lock()
_CACHED_ACTIONS: tuple[ActionRegistry, set[str]] | None = None


_DENIED_EXPOSED_ACTIONS = frozenset({
    "terminal_exec",
    "terminal_run",
    "dev_agent",
    "code_helper",
    "agent_loop",
    "send_message",
    "file_processor",
    "computer_control",
    "computer_input",
})


def _build_exposed_actions() -> tuple[ActionRegistry, set[str]]:
    registry = discover_actions(BASE_DIR / "actions", logger=lambda _m: None)
    allow_write = os.environ.get("JARVIS_TOOL_SERVER_ALLOW_WRITE", "0") == "1"
    allowed_risks = {"read", "write"} if allow_write else {"read"}
    exposed: set[str] = set()
    for name in registry.names():
        if name in _DENIED_EXPOSED_ACTIONS:
            continue
        if registry.risk_class(name) not in allowed_risks:
            continue
        caps = registry.capabilities(name)
        if caps is not None and "destructive" in getattr(caps, "effects", ()):
            continue
        exposed.add(name)
    return registry, exposed


def refresh_actions() -> tuple[ActionRegistry, set[str]]:
    """Rebuild and cache the exposed ActionRegistry snapshot."""
    global _CACHED_ACTIONS
    built = _build_exposed_actions()
    with _CACHE_LOCK:
        _CACHED_ACTIONS = built
    return built


def _exposed_actions() -> tuple[ActionRegistry, set[str]]:
    with _CACHE_LOCK:
        if _CACHED_ACTIONS is not None:
            return _CACHED_ACTIONS
    return refresh_actions()


class _Handler(BaseHTTPRequestHandler):
    server_version = "JarvisToolServer/1"

    def log_message(self, *a):  # noqa: D401
        pass

    def _drain_request_body(self, max_drain: int = _MAX_BODY) -> None:
        """Read bounded POST body before an early JSON error to avoid Windows TCP RST."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if 0 < length <= max_drain:
            with contextlib.suppress(OSError, ValueError):
                self.rfile.read(length)
        self.close_connection = True

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self) -> bool:
        port = int(getattr(self.server, "server_port", PORT))
        host = (self.headers.get("Host") or "").strip()
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _authorized(self) -> bool:
        expected = get_runtime().secrets.get(TOKEN_SECRET_NAME)
        if not expected:
            return False
        provided = self.headers.get("X-JARVIS-TOKEN", "")
        return bool(provided) and hmac.compare_digest(provided, expected)

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._json(403, {"error": "forbidden host"})
        if self.path.rstrip("/") == "/tools":
            if not self._authorized():
                return self._json(401, {"error": "unauthorized"})
            registry, exposed = _exposed_actions()
            tools = [
                {"name": d["name"], "description": d["description"],
                 "inputSchema": to_json_schema(d["parameters"])}
                for d in registry.get_tool_declarations() if d["name"] in exposed
            ]
            return self._json(200, {"tools": tools})
        if self.path.rstrip("/") == "/health":
            if not self._authorized():
                return self._json(401, {"error": "unauthorized"})
            _, exposed = _exposed_actions()
            connectors = getattr(get_runtime(), "connectors", None)
            hc_fn = getattr(connectors, "health_check", None) if connectors is not None else None
            health = hc_fn() if callable(hc_fn) else []
            return self._json(
                200,
                {"ok": True, "tools_count": len(exposed), "connectors_health": health},
            )
        return self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if not self._host_ok():
            self._drain_request_body()
            return self._json(403, {"error": "forbidden host"})
        if not self.path.startswith("/tool/"):
            self._drain_request_body()
            return self._json(404, {"error": "not found"})
        if not self._authorized():
            self._drain_request_body()
            get_runtime().audit.record(tool="tool_server", outcome="failed",
                                       detail="unauthorized", arguments={"path": self.path})
            return self._json(401, {"error": "unauthorized"})

        name = self.path[len("/tool/"):].strip("/")
        registry, exposed = _exposed_actions()
        if name not in exposed:
            self._drain_request_body()
            return self._json(404, {"error": f"unknown or non-exposed tool: {name}"})

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._drain_request_body()
            return self._json(400, {"error": "invalid Content-Length"})
        if length < 0:
            self.close_connection = True
            return self._json(400, {"error": "invalid Content-Length"})
        if length > _MAX_BODY:
            self.close_connection = True
            return self._json(413, {"error": "body too large"})
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid JSON body"})
        args = payload.get("args") if isinstance(payload, dict) else None
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return self._json(400, {"error": "args must be an object"})

        try:
            result = registry.run(name, args, ctx={})
            get_runtime().audit.record(tool=f"tool_server.{name}", outcome="done")
            return self._json(200, {"name": name, "result": str(result)})
        except Exception as exc:
            get_runtime().audit.record(tool=f"tool_server.{name}", outcome="failed",
                                       detail=type(exc).__name__)
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})


def serve(host: str = HOST, port: int = PORT) -> ThreadingHTTPServer:
    _exposed_actions()
    server = ThreadingHTTPServer((host, port), _Handler)
    print(f"[tool_server] listening on http://{host}:{port} (loopback only)")
    threading.Thread(target=server.serve_forever, daemon=True,
                     name="tool-server").start()
    return server


if __name__ == "__main__":
    serve().serve_forever()
