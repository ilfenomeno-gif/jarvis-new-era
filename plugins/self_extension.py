"""Auto-extension: Jarvis writes, validates and hot-loads its own plugins.

``create_plugin`` receives the full source of a new plugin, runs it through the AST security gate
(``core.plugin_guard``: no os/subprocess/sys/shutil/socket, no eval/exec/__import__/open, PLUGIN literal and
``run`` required), saves it under ``plugins/auto_generated/<plugin_name>.py`` and registers it in the live
registry without restarting. Generated plugins always run in the subprocess sandbox. Every attempt is
appended to ``workspace/.audit/plugins.log`` and the user is told by voice (``player.request_say``).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from pathlib import Path

from core.guardrails import resolve_safe_path
from core.paths import get_base_path, get_writable_path
from core.plugin_guard import NAME_RE, validate_plugin_source
from core.plugin_loader import AUTO_GENERATED_DIRNAME, get_active_registry

PLUGIN = {
    "name": "self_extension",
    "description": (
        "Write a NEW Python plugin when no existing tool can do the job: action=create_plugin "
        "(plugin_name, description, code). The code is security-checked, saved and hot-loaded."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "create_plugin (default) | call_plugin | list_plugins | reload | remove_plugin",
            },
            "plugin_name": {"type": "STRING", "description": "snake_case name, 3-41 chars; must equal PLUGIN['name'] in the code."},
            "description": {"type": "STRING", "description": "What the plugin does and why it is needed (goes to the audit log)."},
            "code": {
                "type": "STRING",
                "description": (
                    "COMPLETE plugin source: PLUGIN = {name, description, parameters{type:OBJECT}} + def run(parameters) -> str. "
                    "Stdlib only (urllib, json, re...); no os/subprocess/sys/open/eval."
                ),
            },
            "arguments_json": {"type": "STRING", "description": "call_plugin: JSON object passed to the plugin's run()."},
        },
        "required": [],
    },
    "sandboxed": False,
}

SPOKEN_NOTICE = "Signore, ho creato un nuovo plugin per risolvere questo problema. Lo sto caricando in modo sicuro."
TIMEOUT_MARKER = "Plugin execution timed out"  # text PluginRegistry.run returns when the watchdog killed the plugin
WORKSPACE = get_writable_path() / "workspace"


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _auto_dir(registry) -> Path:
    if registry is not None and registry.auto_dir is not None:
        return Path(registry.auto_dir)
    return get_writable_path() / "plugins" / AUTO_GENERATED_DIRNAME


def _builtin_dir(registry) -> Path:
    if registry is not None and registry.auto_dir is not None:
        return Path(registry.auto_dir).parent
    return get_base_path() / "plugins"


def _audit(event: str, plugin: str, **data) -> None:
    """Append-only audit trail; a failing log must never break the tool."""
    try:
        path = WORKSPACE / ".audit" / "plugins.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "plugin": plugin, **data}
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None)
    if not callable(say):
        return
    with contextlib.suppress(Exception):  # the speech channel is best effort
        say(
            "Di' all'utente, in italiano e brevemente, esattamente questo: "
            f"«{text}» Non invocare strumenti."
        )


def _collision(name: str, registry) -> str | None:
    if (_builtin_dir(registry) / f"{name}.py").exists():
        return f"'{name}' is the name of a built-in plugin and cannot be replaced"
    if registry is not None:
        if name in registry._reserved_tool_names:
            return f"'{name}' is the name of a built-in tool and cannot be replaced"
        if name in registry._plugins and name not in registry.auto_generated_names():
            return f"'{name}' is already used by another plugin"
    return None


def create_plugin(plugin_name, description, code, player=None) -> dict:
    name = str(plugin_name or "").strip()
    desc = str(description or "").strip()
    source = code if isinstance(code, str) else ""
    digest = hashlib.sha256(source.encode("utf-8", "replace")).hexdigest()[:16]
    if not NAME_RE.match(name):
        _audit("rejected", name, reason="invalid name", sha256=digest, description=desc[:300])
        return {"ok": False, "error": "plugin_name must be snake_case: lowercase letters/digits/underscore, 3-41 chars, starting with a letter."}

    result = validate_plugin_source(source, name)
    if not result.ok:
        _audit("rejected", name, errors=result.errors, sha256=digest, description=desc[:300])
        return {
            "ok": False,
            "error": "plugin rejected by security validation: " + result.message(),
            "errors": result.errors,
            "hint": "Fix the listed problems and call create_plugin again with the complete code.",
        }

    registry = get_active_registry()
    problem = _collision(name, registry)
    if problem:
        _audit("rejected", name, reason=problem, sha256=digest, description=desc[:300])
        return {"ok": False, "error": problem}

    folder = _auto_dir(registry)
    target = folder / f"{name}.py"
    try:
        resolve_safe_path(target, allow_plugin_dir=True)
        folder.mkdir(parents=True, exist_ok=True)
    except (PermissionError, OSError) as exc:
        _audit("rejected", name, reason=f"path: {exc}", sha256=digest)
        return {"ok": False, "error": f"cannot write the plugin: {exc}"}

    updated = target.exists()
    _say(player, SPOKEN_NOTICE)
    tmp = target.with_suffix(".py.tmp")
    try:
        tmp.write_text(source, encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        _audit("rejected", name, reason=f"write failed: {exc}", sha256=digest)
        return {"ok": False, "error": f"cannot write the plugin: {exc}"}
    _audit("updated" if updated else "created", name, path=str(target), sha256=digest, description=desc[:300])

    if registry is None:
        return {"ok": True, "plugin": name, "path": str(target), "loaded": False,
                "message": "Plugin salvato; sarà caricato al prossimo avvio."}
    loaded = registry.reload_all_auto_generated()
    if name not in loaded:
        record = next((r for r in registry._all_records if r.file == str(target)), None)
        error = record.error if record else "unknown loading error"
        if not updated:
            target.unlink(missing_ok=True)
        _audit("load_failed", name, error=error, sha256=digest)
        return {"ok": False, "error": f"plugin not loaded: {error}"}
    _audit("loaded", name, path=str(target), sha256=digest)
    declared = registry.get_record(name)
    return {
        "ok": True,
        "plugin": name,
        "path": str(target),
        "loaded": True,
        "updated": updated,
        "parameters": declared.parameters if declared else {},
        "message": (
            f"Plugin '{name}' creato e caricato in {target}. Usalo subito con self_extension "
            f"action='call_plugin' plugin_name='{name}' arguments_json='{{...}}'; "
            "diventerà un tool nativo alla prossima riconnessione della sessione."
        ),
    }


def _call_plugin(name: str, arguments_json) -> dict:
    registry = get_active_registry()
    if registry is None or name not in registry.auto_generated_names():
        return {"ok": False, "error": f"'{name}' is not an auto-generated plugin (use list_plugins)."}
    if isinstance(arguments_json, dict):
        arguments = arguments_json
    else:
        try:
            arguments = json.loads(arguments_json) if str(arguments_json or "").strip() else {}
        except ValueError as exc:
            return {"ok": False, "error": f"arguments_json is not valid JSON: {exc}"}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "arguments_json must be a JSON object."}
    output = registry.run(name, arguments)
    _audit("called", name, arguments=str(arguments)[:300])
    if TIMEOUT_MARKER in str(output):
        _audit("killed", name, reason="watchdog timeout")
        return {"ok": False, "plugin": name, "error": "Plugin execution timed out"}
    return {"ok": True, "plugin": name, "result": output}


def _remove_plugin(name: str) -> dict:
    registry = get_active_registry()
    if not NAME_RE.match(name):
        return {"ok": False, "error": "invalid plugin_name"}
    target = _auto_dir(registry) / f"{name}.py"
    if not target.exists():
        return {"ok": False, "error": f"no auto-generated plugin named '{name}'"}
    target.unlink()
    if registry is not None:
        registry.unload_auto_generated(name)
    _audit("removed", name, path=str(target))
    return {"ok": True, "plugin": name, "removed": True}


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "create_plugin").strip().lower()
    name = str(params.get("plugin_name") or "").strip()
    try:
        if action == "create_plugin":
            return _json(create_plugin(name, params.get("description"), params.get("code"), player=player))
        registry = get_active_registry()
        if action == "list_plugins":
            names = sorted(registry.auto_generated_names()) if registry else []
            return _json({"ok": True, "plugins": [
                {"name": n, "description": registry.get_record(n).description} for n in names
            ]})
        if action == "reload":
            loaded = registry.reload_all_auto_generated() if registry else []
            _audit("reload", "*", loaded=loaded)
            return _json({"ok": True, "loaded": loaded})
        if action == "call_plugin":
            return _json(_call_plugin(name, params.get("arguments_json") or params.get("arguments")))
        if action == "remove_plugin":
            return _json(_remove_plugin(name))
    except Exception as exc:  # noqa: BLE001 - the Live session must never see a traceback
        _audit("error", name or "*", action=action, error=f"{type(exc).__name__}: {exc}")
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return _json({"ok": False, "error": f"unknown action '{action}'", "actions": ["create_plugin", "call_plugin", "list_plugins", "reload", "remove_plugin"]})
