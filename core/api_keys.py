"""
Gemini API key lookup: SecretStore first, plain config/api_keys.json as a
backward-compatible fallback. ``migrate`` moves the key into the SecretStore.
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
from pathlib import Path

from core.secret_store import SecretBackendError, SecretStore

SECRET_NAME = "gemini_api_key"
_BASE = Path(__file__).resolve().parents[1]
_API_KEYS_LOCK = threading.RLock()


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=4, ensure_ascii=False))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def _store(config_dir: Path) -> SecretStore | None:
    try:
        return SecretStore(config_dir / "secrets.json")
    except Exception:
        return None


def _read_plain(config_dir: Path) -> str:
    try:
        data = json.loads((config_dir / "api_keys.json").read_text(encoding="utf-8"))
        return str(data.get("gemini_api_key") or "")
    except Exception:
        return ""


def gemini_api_key(config_dir: Path | None = None) -> str:
    """The Gemini key, or "" when none is configured. Never raises."""
    config_dir = Path(config_dir) if config_dir else _BASE / "config"
    store = _store(config_dir)
    if store is not None:
        try:
            value = store.get(SECRET_NAME)
        except Exception:
            value = None
        if value:
            return value
    return _read_plain(config_dir)


def save_gemini_key(config_dir: Path, key: str, os_name: str,
                    store: SecretStore | None = None) -> bool:
    """Persist the key into the encrypted SecretStore. Fails closed if unavailable."""
    config_dir = Path(config_dir)
    path = config_dir / "api_keys.json"
    with _API_KEYS_LOCK:
        config_dir.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        try:
            active_store = store or SecretStore(config_dir / "secrets.json")
            active_store.set(SECRET_NAME, key)
            if active_store.get(SECRET_NAME) != key:
                raise SecretBackendError("SecretStore verification read-back mismatch.")
        except SecretBackendError:
            raise
        except Exception as exc:
            raise SecretBackendError(f"SecretStore unavailable: {exc}") from exc
        data["os_system"] = os_name
        data["gemini_api_key"] = ""
        _atomic_write_json(path, data)
        return True


def migrate(config_dir: Path | None = None, store: SecretStore | None = None,
            remove_plain: bool = False) -> str:
    """Copy the plain-text key into the SecretStore. With ``remove_plain`` the
    plain-text value is blanked only after the stored copy reads back intact."""
    config_dir = Path(config_dir) if config_dir else _BASE / "config"
    with _API_KEYS_LOCK:
        store = store or SecretStore(config_dir / "secrets.json")
        key = _read_plain(config_dir)
        if not key:
            if store.get(SECRET_NAME):
                return "already migrated"
            return "error: no gemini_api_key found in api_keys.json"
        store.set(SECRET_NAME, key)
        if store.get(SECRET_NAME) != key:
            return "error: stored key failed to read back; plain-text file left untouched"
        if remove_plain:
            path = config_dir / "api_keys.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["gemini_api_key"] = ""
            _atomic_write_json(path, data)
            return "migrated; plain-text key removed"
        return "migrated; plain-text key kept (use --remove-plain to blank it)"
