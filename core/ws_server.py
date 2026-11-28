"""Authenticated, loopback-only WebSocket bridge for JARVIS."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import tempfile
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import websockets

from core.gemini_chat import ask_gemini
from core.logging_config import install_redaction_filter
from core.secret_store import SecretStore

_BASE_DIR = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _BASE_DIR / "config" / "api_keys.json"
_WS_SECRET_NAME = "ws:token"
_LOG_PATH = _BASE_DIR / "logs" / "ws_server.log"
_HOST = "127.0.0.1"
_PORT = int(os.environ.get("JARVIS_WS_PORT", "8766"))
_AUTH_TIMEOUT_SEC = 5.0
_LOG_MAX_BYTES = 1_000_000
_LOG_BACKUP_COUNT = 3

_LOGGER = logging.getLogger("jarvis.ws_server")
_LOGGER.setLevel(logging.INFO)
_SERVER = None
_TOKEN_LOCK = threading.RLock()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def _configure_logging() -> None:
    if any(
        isinstance(handler, RotatingFileHandler)
        and Path(handler.baseFilename) == _LOG_PATH.resolve()
        for handler in _LOGGER.handlers
    ):
        return
    _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        _LOG_PATH,
        maxBytes=_LOG_MAX_BYTES,
        backupCount=_LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    install_redaction_filter(handler)
    _LOGGER.addHandler(handler)


def _load_or_create_token() -> str:
    try:
        with _TOKEN_LOCK:
            store = SecretStore(_CONFIG_PATH.parent / "secrets.json")
            stored = store.get(_WS_SECRET_NAME)
            if isinstance(stored, str) and stored:
                return stored

            config: dict[str, Any] = {}
            legacy_token: str | None = None
            if _CONFIG_PATH.is_file():
                config = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
                if not isinstance(config, dict):
                    raise ValueError("config root must be a JSON object")
                candidate = config.get("ws_token")
                if isinstance(candidate, str) and candidate:
                    legacy_token = candidate

            token = legacy_token or secrets.token_urlsafe(32)
            store.set(_WS_SECRET_NAME, token)
            if "ws_token" in config:
                config.pop("ws_token", None)
                _atomic_write_json(_CONFIG_PATH, config)
            return token
    except (OSError, ValueError, json.JSONDecodeError, Exception) as exc:
        raise RuntimeError(f"Could not load or persist WebSocket token: {exc}") from exc


def _decode_message(raw_message: str | bytes) -> dict[str, Any]:
    if isinstance(raw_message, bytes):
        raw_message = raw_message.decode("utf-8")
    if not isinstance(raw_message, str):
        raise ValueError("message must be JSON text")
    try:
        message = json.loads(raw_message)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid JSON message: {exc}") from exc
    if not isinstance(message, dict):
        raise ValueError("message must be a JSON object")
    return message


async def _send(websocket, message: dict[str, Any]) -> None:
    await websocket.send(json.dumps(message, ensure_ascii=False))


async def _send_status(websocket, state: str, detail: str) -> None:
    await _send(
        websocket,
        {"type": "status", "state": state, "detail": detail},
    )


def _valid_history(history: Any) -> bool:
    if history is None:
        return True
    if not isinstance(history, list):
        return False
    for turn in history:
        if not isinstance(turn, dict) or turn.get("role") not in {"user", "model"}:
            return False
        parts = turn.get("parts")
        if (
            not isinstance(parts, list)
            or not parts
            or any(
                not isinstance(part, dict)
                or not isinstance(part.get("text"), str)
                for part in parts
            )
        ):
            return False
    return True


async def _dispatch_message(websocket, message: dict[str, Any], plugin_registry) -> None:
    message_type = message.get("type")
    if message_type == "ping":
        await _send(websocket, {"type": "pong"})
        return

    if message_type == "chat":
        request_id = message.get("id")
        prompt = message.get("text")
        history = message.get("history")
        if not isinstance(request_id, (str, int)) or not isinstance(prompt, str) or not prompt.strip():
            await _send_status(websocket, "error", "chat requires id and non-empty text")
            return
        if not _valid_history(history):
            await _send_status(websocket, "error", "history must be a list of user/model turns")
            return

        await _send_status(websocket, "busy", "Gemini is responding")
        try:
            answer = await asyncio.to_thread(
                ask_gemini,
                prompt,
                history,
            )
        except Exception as exc:
            _LOGGER.exception("Gemini chat request failed")
            await _send_status(websocket, "error", str(exc))
            return
        await _send(websocket, {"type": "reply", "id": request_id, "text": answer})
        await _send_status(websocket, "ready", "Gemini response complete")
        return

    if message_type == "command":
        request_id = message.get("id")
        name = message.get("name")
        args = message.get("args", {})
        if (
            not isinstance(request_id, (str, int))
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(args, dict)
        ):
            await _send_status(
                websocket,
                "error",
                "command requires id, name, and an object args value",
            )
            return
        if plugin_registry is None or not callable(getattr(plugin_registry, "run", None)):
            await _send_status(websocket, "error", "plugin registry is unavailable")
            return

        await _send_status(websocket, "busy", f"Running plugin {name}")
        try:
            result = await asyncio.to_thread(
                plugin_registry.run,
                name,
                args,
                player=None,
                session_memory=None,
            )
        except Exception as exc:
            _LOGGER.exception("Plugin command %s failed", name)
            await _send_status(websocket, "error", str(exc))
            return
        await _send(
            websocket,
            {"type": "reply", "id": request_id, "text": str(result)},
        )
        await _send_status(websocket, "ready", f"Plugin {name} complete")
        return

    await _send_status(websocket, "error", "unsupported message type")


def _origin_allowed(websocket) -> bool:
    headers = (
        getattr(getattr(websocket, "request", None), "headers", None)
        or getattr(websocket, "request_headers", None)
    )
    if not headers:
        return True
    origin = headers.get("Origin") or headers.get("origin")
    if not origin:
        return True
    host = (urlparse(origin).hostname or "").casefold()
    return host in {"127.0.0.1", "localhost", "::1"}


async def _handle_connection(websocket, token: str, plugin_registry=None) -> None:
    if not _origin_allowed(websocket):
        _LOGGER.warning("Rejected WebSocket connection from disallowed Origin")
        await websocket.close(code=4003, reason="forbidden origin")
        return
    try:
        first_message = await asyncio.wait_for(websocket.recv(), timeout=_AUTH_TIMEOUT_SEC)
        auth = _decode_message(first_message)
    except Exception as exc:
        _LOGGER.warning("WebSocket connection failed authentication parsing: %s", exc)
        await websocket.close(code=4001, reason="authentication required")
        return

    provided_token = auth.get("token")
    if (
        auth.get("type") != "auth"
        or not isinstance(provided_token, str)
        or not hmac.compare_digest(provided_token, token)
    ):
        _LOGGER.warning("Rejected WebSocket connection with invalid authentication")
        await websocket.close(code=4001, reason="invalid authentication")
        return

    await _send(websocket, {"type": "auth_ok"})
    await _send_status(websocket, "ready", "authenticated")
    async for raw_message in websocket:
        try:
            message = _decode_message(raw_message)
            if message.get("type") == "auth":
                await _send_status(websocket, "error", "authentication is already complete")
                continue
            await _dispatch_message(websocket, message, plugin_registry)
        except Exception as exc:
            _LOGGER.exception("Failed to process WebSocket message")
            await _send_status(websocket, "error", str(exc))


async def start_server(
    host: str = _HOST,
    port: int = _PORT,
    plugin_registry=None,
) -> None:
    """Start serving on loopback until stop_server() is called."""
    global _SERVER

    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("WebSocket server host must be a loopback IP address") from exc
    if not address.is_loopback:
        raise ValueError("WebSocket server host must be a loopback IP address")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("WebSocket server port must be between 1 and 65535")
    if _SERVER is not None:
        raise RuntimeError("WebSocket server is already running")

    _configure_logging()
    token = _load_or_create_token()

    async def handler(websocket) -> None:
        await _handle_connection(websocket, token, plugin_registry)

    server = await websockets.serve(handler, host, port)
    _SERVER = server
    _LOGGER.info("WebSocket server listening on %s:%s", host, port)
    try:
        await server.wait_closed()
    finally:
        if _SERVER is server:
            _SERVER = None


async def stop_server() -> None:
    """Stop the active WebSocket server, if one is running."""
    global _SERVER
    server = _SERVER
    if server is None:
        return
    server.close()
    await server.wait_closed()
    if _SERVER is server:
        _SERVER = None
