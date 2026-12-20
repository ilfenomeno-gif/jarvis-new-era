"""Manifest, lifecycle and documentation of auto-generated plugins (stdlib only, no I/O outside the given folder).

``<auto_generated>/manifest.json`` lists every plugin Jarvis wrote: name, version, description, author, dates,
dependencies, required API keys and its lifecycle state. Source of each version is kept under
``<auto_generated>/_versions/<name>/`` (``v<version>.py`` for released versions, ``draft_<timestamp>.py`` for
versions that failed their smoke test).

Lifecycle: ``draft`` -> ``testing`` -> ``active`` -> ``deprecated`` -> ``removed`` (a deprecated version can be
brought back by a rollback).
"""
from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

MANIFEST_NAME = "manifest.json"
VERSIONS_DIRNAME = "_versions"
AUTHOR = "Jarvis"
SCHEMA = 1

STATES = ("draft", "testing", "active", "deprecated", "removed")
TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"draft"}),
    "draft": frozenset({"testing", "removed"}),
    "testing": frozenset({"active", "draft", "removed"}),
    "active": frozenset({"deprecated", "removed"}),
    "deprecated": frozenset({"active", "removed"}),  # deprecated -> active is a rollback
    "removed": frozenset(),
}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def can_transition(old: str | None, new: str) -> bool:
    return new in TRANSITIONS.get(old or "new", frozenset())


def manifest_path(folder: Path) -> Path:
    return Path(folder) / MANIFEST_NAME


def versions_dir(folder: Path, name: str) -> Path:
    return Path(folder) / VERSIONS_DIRNAME / name


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("plugins"), dict) else None


def load(folder: Path) -> dict:
    """The manifest of ``folder``. A damaged file is set aside as ``manifest.json.corrupt-<ts>`` and the last good copy
    (``manifest.json.bak``) is used, so a truncated write never wipes the version history."""
    path = manifest_path(folder)
    data = _read_json(path)
    if data is not None:
        return data
    if path.exists():
        with contextlib.suppress(OSError):
            os.replace(path, path.with_name(f"{MANIFEST_NAME}.corrupt-{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"))
        backup = _read_json(path.with_name(MANIFEST_NAME + ".bak"))
        if backup is not None:
            return backup
    return {"schema": SCHEMA, "plugins": {}}


def save(folder: Path, data: dict) -> Path:
    path = manifest_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    data["schema"] = SCHEMA
    data["generated"] = now()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    if _read_json(path) is not None:  # keep the previous good manifest next to the new one
        with contextlib.suppress(OSError):
            shutil.copyfile(path, path.with_name(MANIFEST_NAME + ".bak"))
    os.replace(tmp, path)
    return path


def auto_generated_names(folder: Path | None) -> frozenset[str]:
    """Names other plugins may import: manifest entries flagged ``auto_generated`` that are not removed."""
    if folder is None:
        return frozenset()
    return frozenset(
        name for name, entry in load(folder)["plugins"].items()
        if isinstance(entry, dict) and entry.get("auto_generated") is True and entry.get("status") in ("active", "testing")
    )


def next_version(previous: str | None) -> str:
    """``1.0`` for a new plugin, then ``1.1``, ``1.2``..."""
    if not previous:
        return "1.0"
    match = re.match(r"^(\d+)\.(\d+)", previous)
    if not match:
        return "1.0"
    return f"{match.group(1)}.{int(match.group(2)) + 1}"


def new_entry(name: str, description: str, *, template: str | None, dependencies: list, requires_keys: list,
              host_info: bool, allowed_hosts: list | None = None) -> dict:
    stamp = now()
    return {
        "name": name, "description": description, "author": AUTHOR, "created": stamp, "updated": stamp,
        "version": None, "active_version": None, "status": "new", "auto_generated": True, "template": template,
        "dependencies": list(dependencies), "requires_keys": list(requires_keys), "host_info": bool(host_info),
        "allowed_hosts": list(allowed_hosts) if allowed_hosts is not None else None, "failures": 0,
        "last_error": "", "versions": [],
    }


def dependents_of(folder: Path | None, name: str) -> list[str]:
    """Names of the plugin files in ``folder`` that import auto-generated plugin ``name`` (composition)."""
    if folder is None or not Path(folder).is_dir():
        return []
    prefix = "plugins.auto_generated"
    found = []
    for path in sorted(Path(folder).glob("*.py")):
        if path.stem == name or path.stem.startswith("_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                hit = any(a.name == f"{prefix}.{name}" or a.name.startswith(f"{prefix}.{name}.") for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                hit = ((node.module == prefix and any(a.name == name for a in node.names))
                       or node.module == f"{prefix}.{name}" or (node.module or "").startswith(f"{prefix}.{name}."))
            else:
                continue
            if hit:
                found.append(path.stem)
                break
    return found


def _network_label(hosts) -> str:
    if hosts is None:
        return "any public host (legacy plugin, no declaration)"
    if not hosts:
        return "none"
    return "any public host" if "*" in hosts else ", ".join(f"`{h}`" for h in hosts)


def render_docs(data: dict) -> str:
    """``docs/auto_generated_plugins.md``: one section per plugin, built from the manifest alone."""
    plugins = [e for e in data.get("plugins", {}).values() if isinstance(e, dict)]
    lines = [
        "# Auto-generated plugins", "",
        "_Generated by `plugins/self_extension.py` from `plugins/auto_generated/manifest.json`. Do not edit by hand._", "",
        f"Plugins: {len(plugins)} ({sum(1 for e in plugins if e.get('status') == 'active')} active)", "",
    ]
    if not plugins:
        lines.append("No plugin has been generated yet.")
    for entry in sorted(plugins, key=lambda e: e.get("name", "")):
        deps = ", ".join(entry.get("dependencies") or []) or "none (standard library)"
        keys = ", ".join(f"`{k}`" for k in entry.get("requires_keys") or []) or "none"
        lines += [
            f"## {entry.get('name')}", "",
            str(entry.get("description") or "").strip() or "_no description_", "",
            f"- Status: **{entry.get('status')}**",
            f"- Version: {entry.get('version') or 'n/a'} (active: {entry.get('active_version') or 'none'})",
            f"- Author: {entry.get('author', AUTHOR)}",
            f"- Created: {entry.get('created', '')} - updated: {entry.get('updated', '')}",
            f"- Template: {entry.get('template') or 'custom code'}",
            f"- Dependencies: {deps}",
            f"- Required API keys: {keys} (stored in `~/.jarvis/env`)",
            f"- Network: {_network_label(entry.get('allowed_hosts'))}",
        ]
        if entry.get("failures"):
            lines.append(f"- Consecutive crashes: {entry['failures']}")
        if entry.get("last_error"):
            lines.append(f"- Last error: {entry['last_error']}")
        history = entry.get("versions") or []
        if history:
            lines += ["", "| Version | Status | Date |", "| --- | --- | --- |",
                      *(f"| {v.get('version')} | {v.get('status')} | {v.get('ts', '')} |" for v in history)]
        lines += ["", f"Usage: `self_extension action='call_plugin' plugin_name='{entry.get('name')}' arguments_json='{{...}}'`", ""]
    return "\n".join(lines).rstrip() + "\n"
