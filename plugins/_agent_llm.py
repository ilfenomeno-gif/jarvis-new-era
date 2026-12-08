"""Minimal OpenAI-compatible chat client used by the sub-agent supervisor.

Why separate from ``providers/``: that package speaks the Gemini Live dialect and
is configured from the UI (keys stored in api_keys.json). Sub-agents need one
plain text completion and keys from the process environment only, so this is a
small stdlib client with no import-time cost and no required dependency.

API keys are read from environment variables at call time and are never written
to config, logs or error messages.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from core.paths import get_writable_path

BASE_DIR = get_writable_path()
CONFIG_PATH = BASE_DIR / "config" / "subagents.json"

# DeepSeek: base URL and model names verified against https://api-docs.deepseek.com/
PRESETS: dict[str, dict] = {
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "api_key_env": "DEEPSEEK_API_KEY",
    },
    # Gemini OpenAI-compatible endpoint: https://ai.google.dev/gemini-api/docs/openai
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-4-hydrogen",
        "api_key_env": "GEMINI_API_KEY",
    },
    # OpenRouter OpenAI-compatible API: https://openrouter.ai/docs/quickstart
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "minimax/minimax-m2.5:free",
        "api_key_env": "OPENROUTER_API_KEY",
    },
    # Local Ollama OpenAI-compatible API: https://docs.ollama.com/api/openai-compatibility
    # The key is required by the client but ignored by Ollama, hence the default.
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model": "qwen3",
        "api_key_env": "OLLAMA_API_KEY",
        "api_key_default": "ollama",
    },
}

HttpFn = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]

_MAX_ATTEMPTS = 5  # first try + 4 retries, waits ~1s, 2s, 4s, 8s
_BACKOFF_BASE_S = 1.0
_RETRY_STATUSES = {429, 503}
_sleep = time.sleep  # indirection so tests can avoid real waiting


class ProviderError(RuntimeError):
    pass


def _default_http(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https/http base_url from local config
            return response.status, response.read(4_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2000)


def _reply_text(choice: dict) -> str | None:
    """Text of a chat choice; native tool_calls become the supervisor's ``{"tool","args"}`` JSON.

    Returns None only when the choice has neither text nor tool calls nor a recognisable shape.
    """
    message = choice.get("message")
    if not isinstance(message, dict):
        text = choice.get("text")
        return text if isinstance(text, str) else None
    content = message.get("content")
    if isinstance(content, list):  # content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if isinstance(content, str) and content.strip():
        return content
    calls = message.get("tool_calls")
    if isinstance(calls, list) and calls:
        fn = calls[0].get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                args = {}
        if fn.get("name"):
            return json.dumps({"tool": fn["name"], "args": args if isinstance(args, dict) else {}})
    if "content" in message or "tool_calls" in message:
        return content if isinstance(content, str) else ""
    return None


class OpenAICompatChat:
    def __init__(
        self,
        name: str,
        base_url: str,
        model: str,
        api_key_env: str = "",
        timeout: float = 120.0,
        http: HttpFn | None = None,
        api_key_default: str = "",
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self.api_key_default = api_key_default
        self.timeout = timeout
        self._http = http or _default_http

    def _api_key(self) -> str:
        return os.environ.get(self.api_key_env, "").strip() or self.api_key_default

    @property
    def available(self) -> bool:
        return not self.api_key_env or bool(self._api_key())

    def _post_with_retry(self, headers: dict, body: bytes) -> tuple[int, bytes]:
        """Retry only transient statuses (429/503) with exponential backoff + jitter.

        Why: Google documents retry with backoff for these; other 4xx are permanent
        and must fail fast. Only the status code is surfaced, never headers or body.
        """
        status, raw = 0, b""
        for attempt in range(_MAX_ATTEMPTS):
            status, raw = self._http("POST", f"{self.base_url}/chat/completions", headers, body, self.timeout)
            if status not in _RETRY_STATUSES or attempt == _MAX_ATTEMPTS - 1:
                break
            _sleep(_BACKOFF_BASE_S * (2**attempt) + random.uniform(0, 0.25))
        return status, raw

    def chat(self, messages: list[dict], max_tokens: int = 2048) -> str:
        if not self.available:
            raise ProviderError(f"provider '{self.name}' is disabled: {self.api_key_env} is not set")
        headers = {"Content-Type": "application/json", "User-Agent": "jarvis-subagents/1.0"}
        if self.api_key_env:
            headers["Authorization"] = f"Bearer {self._api_key()}"
        body = json.dumps(
            {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": False}
        ).encode("utf-8")
        try:
            status, raw = self._post_with_retry(headers, body)
        except OSError as exc:
            raise ProviderError(f"provider '{self.name}' unreachable: {type(exc).__name__}") from exc
        if status != 200:
            raise ProviderError(f"provider '{self.name}' returned HTTP {status}")
        try:
            choice = json.loads(raw.decode("utf-8", errors="replace"))["choices"][0]
            text = _reply_text(choice)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderError(f"provider '{self.name}' returned an unexpected payload") from exc
        if text is None:
            raise ProviderError(f"provider '{self.name}' returned an unexpected payload")
        return text


def load_agent_config(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def build_provider(name: str, config: dict, http: HttpFn | None = None, model: str | None = None):
    """Provider for ``name`` or None when unknown/disabled (never raises)."""
    spec = dict(PRESETS.get(name, {}))
    custom = (config.get("providers") or {}).get(name)
    if isinstance(custom, dict):
        spec.update({k: v for k, v in custom.items() if isinstance(v, str)})
    if not spec.get("base_url") or not spec.get("model"):
        return None
    timeout = config.get("timeout")
    kwargs = {"timeout": float(timeout)} if isinstance(timeout, (int, float)) and timeout > 0 else {}
    provider = OpenAICompatChat(
        name,
        spec["base_url"],
        model or spec["model"],
        spec.get("api_key_env", ""),
        http=http,
        api_key_default=spec.get("api_key_default", ""),
        **kwargs,
    )
    return provider if provider.available else None


def provider_for_role(role: str, config: dict, factory=build_provider):
    """Per-role provider/model from config, falling back to ``default_provider``."""
    override = (config.get("roles") or {}).get(role)
    override = override if isinstance(override, dict) else {}
    default_name = config.get("default_provider") or "deepseek"
    name = override.get("provider") or default_name
    model = override.get("model")
    # The global model belongs to the default provider; don't leak it to another one.
    if not isinstance(model, str) and name == default_name:
        model = config.get("model")
    return factory(str(name), config, model=model if isinstance(model, str) else None)
