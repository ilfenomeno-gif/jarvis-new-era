"""API keys outside the repository: lookup order ``~/.jarvis/env`` -> project ``.env`` -> process environment.

``~/.jarvis/env`` holds ``NAME=value`` lines. Values saved by Jarvis are written as ``NAME=b64:<base64>``: that is
only obfuscation against shoulder surfing, NOT encryption. For real protection use the Windows Credential Manager
(``cmdkey`` / ``keyring``). Plain ``NAME=value`` lines written by hand are read as well.
Keys are never logged and never returned inside error messages.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from pathlib import Path

from core.paths import get_writable_path

KEY_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_MISSING_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:API_KEY|KEY|TOKEN))\b")
_MISSING_HINT_RE = re.compile(r"not configured|not set|is disabled|missing|set\s+[A-Z]", re.I)
_B64_PREFIX = "b64:"

# Friendly name used in the spoken question ("la chiave Tavily").
SERVICE_LABELS = {
    "TAVILY_API_KEY": "Tavily",
    "GEMINI_API_KEY": "Gemini",
    "DEEPSEEK_API_KEY": "DeepSeek",
    "BRAVE_API_KEY": "Brave",
    "OPENROUTER_API_KEY": "OpenRouter",
}


def user_env_path() -> Path:
    home = os.environ.get("JARVIS_HOME", "").strip()
    return (Path(home) if home else Path.home() / ".jarvis") / "env"


def project_env_path() -> Path:
    return get_writable_path() / ".env"


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if value.startswith(_B64_PREFIX):
            try:
                value = base64.b64decode(value[len(_B64_PREFIX):], validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                continue
        if KEY_NAME_RE.match(name) and value:
            values[name] = value
    return values


def _read(path: Path) -> dict[str, str]:
    try:
        return parse_env(path.read_text(encoding="utf-8"))
    except OSError:
        return {}


def find_key(name: str) -> tuple[str, str] | None:
    """``(value, source)`` for ``name`` searching ``~/.jarvis/env``, the project ``.env``, then the environment."""
    if not KEY_NAME_RE.match(name or ""):
        return None
    for label, path in (("~/.jarvis/env", user_env_path()), (".env", project_env_path())):
        value = _read(path).get(name)
        if value:
            return value, label
    value = os.environ.get(name, "").strip()
    return (value, "environment") if value else None


def resolve_key(name: str) -> str | None:
    """Find ``name`` and export it to this process (so plugins reading ``os.environ`` see it). None when absent."""
    found = find_key(name)
    if found is None:
        return None
    os.environ.setdefault(name, found[0])
    return found[1]


def save_key(name: str, value: str) -> Path:
    """Store ``name`` in ``~/.jarvis/env`` (base64-obfuscated) and export it to this process."""
    value = str(value or "").strip()
    if not KEY_NAME_RE.match(name or ""):
        raise ValueError("invalid key name")
    if not value or "\n" in value or "\r" in value:
        raise ValueError("invalid key value")
    path = user_env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                 if ln.split("=", 1)[0].strip().removeprefix("export ").strip() != name]
    except OSError:
        lines = []
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    lines.append(f"{name}={_B64_PREFIX}{encoded}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    os.environ[name] = value
    return path


def missing_key_in(error: str) -> str | None:
    """Name of the API key an error message says is missing (``not configured: set TAVILY_API_KEY``), if any."""
    text = str(error or "")
    if not _MISSING_HINT_RE.search(text):
        return None
    match = _MISSING_KEY_RE.search(text)
    return match.group(1) if match else None


def ask_for_key_message(name: str, purpose: str = "completare questa ricerca") -> str:
    label = SERVICE_LABELS.get(name)
    what = f"la chiave {label}" if label else f"la chiave {name}"
    return f"Signore, per {purpose} mi serve {what}. Vuoi fornirla?"
