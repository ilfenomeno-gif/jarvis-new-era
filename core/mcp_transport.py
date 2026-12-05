"""
MCP transports that plug into ``ConnectorRegistry.set_invoker``.

* ``stdio_invoker`` reuses an already-started ``McpStdioClient``.
* ``HttpMcpInvoker`` speaks streamable-HTTP JSON-RPC (initialize, tools/call).

Connector tool refs are namespaced (``gmail.search``); the remote server sees
the bare name unless a ``tool_map`` says otherwise.
"""
from __future__ import annotations

import ipaddress
import json
import threading
import time
from collections.abc import Callable
from urllib.parse import urlparse

import requests

from core.diagnostic_events import emit_event

PROTOCOL_VERSION = "2025-03-26"
_TRANSIENT_HTTP_CODES = frozenset({429, 502, 503, 504})


class CircuitBreaker:
    """Lightweight thread-safe circuit breaker for MCP/API endpoints."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout_sec: float = 30.0) -> None:
        self._failure_threshold = max(1, int(failure_threshold))
        self._recovery_timeout_sec = max(0.1, float(recovery_timeout_sec))
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_until = 0.0
        self._last_error = ""

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_until > 0.0:
                if time.monotonic() < self._opened_until:
                    return "open"
                return "half_open"
            return "closed"

    def allow_request(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_until = 0.0
            self._last_error = ""

    def record_failure(self, error: str = "") -> None:
        with self._lock:
            self._failures += 1
            if error:
                self._last_error = error[:300]
            if self._failures >= self._failure_threshold:
                self._opened_until = time.monotonic() + self._recovery_timeout_sec

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            if self._opened_until > 0.0:
                state = "open" if time.monotonic() < self._opened_until else "half_open"
            else:
                state = "closed"
            return {
                "state": state,
                "failures": self._failures,
                "last_error": self._last_error,
            }


class McpTransportError(RuntimeError):
    pass


def _check_endpoint(endpoint: str) -> None:
    parsed = urlparse(endpoint)
    host = parsed.hostname or ""
    loopback = host == "localhost"
    try:
        loopback = loopback or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
        raise McpTransportError("MCP endpoints must use https (http only on loopback).")


def _bare(tool_ref: str, tool_map: dict[str, str] | None) -> str:
    if tool_map and tool_ref in tool_map:
        return tool_map[tool_ref]
    return tool_ref.split(".", 1)[-1]


def result_text(result: dict) -> str:
    parts = [e.get("text", "") for e in result.get("content", [])
             if isinstance(e, dict) and e.get("type") == "text"]
    if result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    text = "\n".join(p for p in parts if p) or "Done."
    if result.get("isError"):
        raise McpTransportError(text)
    return text


def stdio_invoker(client, tool_map: dict[str, str] | None = None) -> Callable[[str, dict], str]:
    def invoke(tool_ref: str, arguments: dict) -> str:
        return result_text(client.call_tool(_bare(tool_ref, tool_map), arguments))
    return invoke


class HttpMcpInvoker:
    def __init__(self, endpoint: str, token_getter: Callable[[], str | None],
                 tool_map: dict[str, str] | None = None,
                 timeout: float | tuple[float, float] = 30.0,
                 session: requests.Session | None = None,
                 max_retries: int = 2,
                 backoff_base_sec: float = 0.2,
                 circuit_breaker: CircuitBreaker | None = None,
                 sleep_fn: Callable[[float], None] = time.sleep) -> None:
        _check_endpoint(endpoint)
        self._endpoint = endpoint
        self._token_getter = token_getter
        self._tool_map = tool_map
        self._timeout = timeout
        self._http = session or requests.Session()
        self._session_id: str | None = None
        self._next_id = 0
        self._initialized = False
        self._max_retries = max(0, int(max_retries))
        self._backoff_base_sec = max(0.0, float(backoff_base_sec))
        self._breaker = circuit_breaker or CircuitBreaker()
        self._sleep = sleep_fn

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self._initialized:
            headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
        token = self._token_getter()
        if token:
            headers["Authorization"] = "Bearer " + token
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    @staticmethod
    def _decode(response: requests.Response) -> dict:
        if "text/event-stream" in response.headers.get("Content-Type", ""):
            data_lines: list[str] = []
            for raw_line in response.iter_lines(decode_unicode=True):
                line = (
                    raw_line.decode("utf-8")
                    if isinstance(raw_line, bytes)
                    else raw_line
                )
                if not line:
                    if data_lines:
                        return HttpMcpInvoker._parse_json("\n".join(data_lines))
                    continue
                if line.startswith("data:"):
                    data = line[5:]
                    data_lines.append(data[1:] if data.startswith(" ") else data)
            if data_lines:
                return HttpMcpInvoker._parse_json("\n".join(data_lines))
            raise McpTransportError("Empty event stream from MCP server.")
        payload = "\n".join(
            line.decode("utf-8") if isinstance(line, bytes) else line
            for line in response.iter_lines(decode_unicode=True)
        )
        return HttpMcpInvoker._parse_json(payload)

    @staticmethod
    def _parse_json(payload: str) -> dict:
        try:
            result = json.loads(payload)
        except json.JSONDecodeError as exc:
            preview = payload[:240].replace("\r", "\\r").replace("\n", "\\n")
            raise McpTransportError(
                f"Invalid JSON from MCP server ({exc}). Payload preview: {preview}"
            ) from exc
        if not isinstance(result, dict):
            raise McpTransportError("MCP server returned a non-object JSON response.")
        return result

    @staticmethod
    def _redact_detail(text: str, headers: dict[str, str]) -> str:
        token = headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if token:
            text = text.replace(token, "[REDACTED]")
        return text

    def _retry_delay(self, attempt: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                return min(5.0, max(0.0, float(retry_after)))
            except ValueError:
                pass
        return min(5.0, self._backoff_base_sec * (2 ** attempt))

    def _post(self, payload: dict, expect_reply: bool = True) -> dict:
        if not self._breaker.allow_request():
            snap = self._breaker.snapshot()
            raise McpTransportError(
                f"MCP circuit breaker open: {snap.get('last_error') or 'endpoint unavailable'}"
            )
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            headers = self._headers()
            try:
                response = self._http.post(
                    self._endpoint, json=payload, headers=headers,
                    timeout=self._timeout, stream=True,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                msg = self._redact_detail(f"MCP transport {type(exc).__name__}: {exc}", headers)
                last_exc = McpTransportError(msg)
                if attempt < self._max_retries:
                    emit_event(
                        "retry",
                        "warning",
                        "Nuovo tentativo di trasporto MCP.",
                        source="mcp.http",
                        metrics={"attempt": attempt + 1, "max_retries": self._max_retries},
                        tags=("mcp", "retry"),
                    )
                    self._sleep(self._retry_delay(attempt))
                    continue
                self._breaker.record_failure(msg)
                emit_event(
                    "mcp_timeout" if isinstance(exc, requests.Timeout) else "mcp_connection_failed",
                    "error",
                    "Trasporto MCP non riuscito dopo i tentativi configurati.",
                    source="mcp.http",
                    metrics={"attempts": attempt + 1, "error_type": type(exc).__name__},
                    tags=("mcp", "network"),
                )
                raise last_exc from exc

            try:
                if response.status_code in _TRANSIENT_HTTP_CODES:
                    detail = self._redact_detail(response.text.strip(), headers)[:500]
                    msg = f"MCP server returned HTTP {response.status_code}"
                    if detail:
                        msg += f": {detail}"
                    retry_after = response.headers.get("Retry-After")
                    last_exc = McpTransportError(msg)
                    if attempt < self._max_retries:
                        emit_event(
                            "retry",
                            "warning",
                            "Nuovo tentativo dopo risposta HTTP transitoria MCP.",
                            source="mcp.http",
                            metrics={"attempt": attempt + 1, "status_code": response.status_code},
                            tags=("mcp", "retry"),
                        )
                        self._sleep(self._retry_delay(attempt, retry_after))
                        continue
                    self._breaker.record_failure(msg)
                    emit_event(
                        "rate_limit" if response.status_code == 429 else "http_5xx",
                        "error",
                        "Endpoint MCP ha restituito una risposta HTTP transitoria.",
                        source="mcp.http",
                        metrics={"status_code": response.status_code, "attempts": attempt + 1},
                        tags=("mcp", "http"),
                    )
                    raise last_exc
                if response.status_code >= 400:
                    detail = self._redact_detail(response.text.strip(), headers)
                    if len(detail) > 500:
                        detail = detail[:500] + "…"
                    message = f"MCP server returned HTTP {response.status_code}"
                    if detail:
                        message += f": {detail}"
                    self._breaker.record_failure(message)
                    emit_event(
                        "mcp_http_error",
                        "error",
                        "Endpoint MCP ha restituito un errore HTTP.",
                        source="mcp.http",
                        metrics={"status_code": response.status_code},
                        tags=("mcp", "http"),
                    )
                    raise McpTransportError(message)
                self._session_id = response.headers.get("Mcp-Session-Id", self._session_id)
                try:
                    result = self._decode(response) if expect_reply else {}
                except Exception as exc:
                    self._breaker.record_failure(str(exc)[:300])
                    emit_event(
                        "mcp_schema_error",
                        "error",
                        "Risposta JSON-RPC MCP non valida.",
                        source="mcp.http",
                        metrics={"error_type": type(exc).__name__},
                        tags=("mcp", "schema"),
                    )
                    raise
                self._breaker.record_success()
                return result
            finally:
                response.close()
        if last_exc is not None:
            raise last_exc
        raise McpTransportError("MCP request failed.")

    def health_check(self) -> dict[str, object]:
        """Probe MCP endpoint readiness without exposing credentials."""
        t0 = time.perf_counter()
        snap = self._breaker.snapshot()
        if snap["state"] == "open":
            return {
                "state": "unreachable",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "last_error": str(snap.get("last_error") or "circuit breaker open"),
                "circuit": "open",
            }
        try:
            self._post({"jsonrpc": "2.0", "id": "health", "method": "ping", "params": {}})
            return {
                "state": "ready",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "last_error": "",
                "circuit": self._breaker.state,
            }
        except Exception as exc:
            return {
                "state": "unreachable" if self._breaker.state == "open" else "degraded",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "last_error": str(exc)[:300],
                "circuit": self._breaker.state,
            }

    def _rpc(self, method: str, params: dict) -> dict:
        self._next_id += 1
        reply = self._post({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        if "error" in reply:
            err = reply["error"]
            detail = err.get("message", err) if isinstance(err, dict) else err
            raise McpTransportError(str(detail))
        return reply.get("result", {})

    def _ensure_session(self) -> None:
        if self._session_id is not None:
            return
        self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                 "clientInfo": {"name": "jarvis", "version": "1"}})
        self._session_id = self._session_id or ""
        self._initialized = True
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_reply=False)

    def __call__(self, tool_ref: str, arguments: dict) -> str:
        self._ensure_session()
        return result_text(self._rpc("tools/call", {"name": _bare(tool_ref, self._tool_map),
                                                    "arguments": arguments}))
