"""Auto-extension: Jarvis writes, tests, versions and hot-loads its own plugins (the "plugin factory").

Pipeline of ``create_plugin`` (code given by the model, or rendered from ``plugins/_plugin_templates`` when empty):

1. security gate ``core.plugin_guard`` (AST allowlist, PLUGIN literal, ``run``), name collisions;
2. optional dependencies are installed into the isolated ``venv_auto_generated/`` (``core.plugin_deps``);
3. the candidate is saved as ``_versions/<name>/draft_<ts>.py`` (state ``draft``);
4. missing API keys (``PLUGIN["requires_keys"]``) keep it draft and Jarvis asks the user (voice + inline wizard);
5. state ``testing``: smoke test in the sandbox with ``PLUGIN["example"]``/``smoke_args``;
6. pass -> promoted to ``plugins/auto_generated/<name>.py``, registry reloaded, state ``active`` (the previous
   version becomes ``deprecated`` and can be restored with ``rollback``); fail -> it stays a draft and the
   previous version, if any, keeps running.

Lifecycle ``draft -> testing -> active -> deprecated -> removed``; every transition is appended to
``workspace/.audit/plugins.log`` (event ``lifecycle``) and the state lives in ``manifest.json``
(``docs/auto_generated_plugins.md`` is regenerated from it). Generated plugins always run in the subprocess sandbox.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from core import env_secrets, plugin_deps, plugin_manifest, plugin_sandbox, task_queue
from core.guardrails import resolve_safe_path
from core.paths import get_base_path, get_writable_path
from core.plugin_guard import NAME_RE, validate_plugin_source
from core.plugin_loader import AUTO_GENERATED_DIRNAME, _inject_runtime_context, get_active_registry
from plugins._plugin_templates import KINDS, choose_template, render_template

PLUGIN = {
    "name": "self_extension",
    "description": (
        "Plugin factory. Write a NEW Python plugin when no existing tool can do the job: action=create_plugin "
        "(plugin_name, description, code; code may be empty to start from a template chosen from the description). "
        "The plugin is security-checked, smoke-tested and only then activated. Also: list, inspect, upgrade, "
        "deprecate, rollback, configure (API key), call_plugin, remove_plugin."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "create_plugin (default) | upgrade | list | inspect | deprecate | rollback | configure | "
                    "call_plugin | reload | remove_plugin | retest (run the smoke test again on a draft)"
                ),
            },
            "plugin_name": {"type": "STRING", "description": "snake_case name, 3-41 chars; must equal PLUGIN['name'] in the code."},
            "description": {"type": "STRING", "description": "What the plugin does and why it is needed (also picks the template)."},
            "code": {
                "type": "STRING",
                "description": (
                    "COMPLETE plugin source: PLUGIN = {name, description, parameters{type:OBJECT}} + def run(parameters) -> str. "
                    "Stdlib only (urllib, json, re...); no os/subprocess/sys/open/eval. Optional PLUGIN keys: version, "
                    "dependencies, requires_keys (read from parameters['_config']), allowed_hosts (REQUIRED when the code "
                    "uses urllib.request: [\"api.example.com\"], or [\"*\"] if the host is only known at run time), "
                    "example (smoke test arguments), host_info. Leave empty to render a template."
                ),
            },
            "template": {"type": "STRING", "description": "api_client | file_processor | data_transformer | system_info | web_scraper"},
            "template_options": {
                "type": "STRING",
                "description": "JSON for the template: base_url, api_key_name, api_key_param, use_bs4.",
            },
            "arguments_json": {"type": "STRING", "description": "call_plugin / smoke test: JSON object passed to run()."},
            "key_name": {"type": "STRING", "description": "configure: API key name, e.g. OPENWEATHER_API_KEY."},
            "key_value": {"type": "STRING", "description": "configure: the API key (stored base64-encoded in ~/.jarvis/env)."},
            "version": {"type": "STRING", "description": "rollback / inspect: a specific version, e.g. 1.0."},
            "force": {"type": "BOOLEAN", "description": "deprecate / remove_plugin: proceed even if other plugins import it."},
        },
        "required": [],
    },
    "sandboxed": False,
}

SPOKEN_NOTICE = "Signore, ho creato un nuovo plugin per risolvere questo problema. Lo sto caricando in modo sicuro."
TIMEOUT_MARKER = "Plugin execution timed out"  # text PluginRegistry.run returns when the watchdog killed the plugin
SMOKE_TIMEOUT_SEC = plugin_sandbox.AUTO_GENERATED_TIMEOUT_SEC
WORKSPACE = get_writable_path() / "workspace"
ACTIONS = ["create_plugin", "upgrade", "list", "inspect", "deprecate", "rollback", "configure", "call_plugin", "reload",
           "remove_plugin", "retest"]
_ERROR_PREFIXES = ("error", "errore", "sir, ")
_REPORT_ERROR_HINT = ("Tell the user this exact error text. Do NOT invent causes such as 'timeout' or "
                      "'connection problems'; if it says HTTP 401, say HTTP 401.")
_LOCK = threading.RLock()  # manifest read-modify-write; the key wizard completes on its own thread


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


def _docs_path(folder: Path) -> Path:
    return folder.parent.parent / "docs" / "auto_generated_plugins.md"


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


# --------------------------------------------------------------------------- manifest / lifecycle
@dataclass
class _Ctx:
    name: str
    folder: Path
    registry: object
    manifest: dict

    @property
    def target(self) -> Path:
        return self.folder / f"{self.name}.py"

    @property
    def vdir(self) -> Path:
        return plugin_manifest.versions_dir(self.folder, self.name)

    @property
    def entry(self) -> dict | None:
        return self.manifest["plugins"].get(self.name)

    def commit(self) -> None:
        """Persist manifest.json and regenerate the docs."""
        plugin_manifest.save(self.folder, self.manifest)
        with contextlib.suppress(OSError):
            docs = _docs_path(self.folder)
            docs.parent.mkdir(parents=True, exist_ok=True)
            docs.write_text(plugin_manifest.render_docs(self.manifest), encoding="utf-8")


def _ctx(name: str) -> _Ctx:
    registry = get_active_registry()
    folder = _auto_dir(registry)
    return _Ctx(name, folder, registry, plugin_manifest.load(folder))


def _version_key(version: str) -> tuple:
    return tuple(int(p) for p in str(version).split(".") if p.isdigit())


def _pick_version(entry: dict | None, declared: str | None) -> str:
    used = {v["version"] for v in (entry or {}).get("versions", [])}
    if declared and declared not in used:
        return declared
    version = plugin_manifest.next_version(max(used, key=_version_key, default=None))
    while version in used:
        version = plugin_manifest.next_version(version)
    return version


def _move(ctx: _Ctx, vrec: dict, new: str, reason: str = "") -> None:
    """Change the lifecycle state of one version (illegal jumps are refused) and log it."""
    old = vrec.get("status", "new")
    if not plugin_manifest.can_transition(old, new):
        raise ValueError(f"illegal lifecycle transition {old} -> {new} for {ctx.name} v{vrec.get('version')}")
    vrec["status"] = new
    vrec["ts"] = plugin_manifest.now()
    _audit("lifecycle", ctx.name, version=vrec.get("version"), from_state=old, to_state=new, reason=reason[:200])


def _refresh(entry: dict) -> None:
    """The entry shows the live version, or the newest version when nothing is live."""
    versions = entry["versions"]
    live = next((v for v in reversed(versions) if v["status"] == "active"), None)
    shown = live or (versions[-1] if versions else None)
    entry["status"] = shown["status"] if shown else "new"
    entry["version"] = shown["version"] if shown else None
    entry["active_version"] = live["version"] if live else None
    entry["updated"] = plugin_manifest.now()


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _draft_file(ctx: _Ctx) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    name, n = f"draft_{stamp}.py", 1
    while (ctx.vdir / name).exists():
        name, n = f"draft_{stamp}_{n}.py", n + 1
    return name


# --------------------------------------------------------------------------- smoke test
def _looks_like_error(output: str) -> bool:
    text = str(output or "").strip()
    if text.lower().startswith(_ERROR_PREFIXES):
        return True
    if text.startswith("{"):
        with contextlib.suppress(ValueError):
            data = json.loads(text)
            return isinstance(data, dict) and data.get("ok") is False
    return False


def _error_detail(output: str) -> str:
    """The plugin's own error text, without the 'Error:'/'Sir,' wrapper, so the LLM can quote it verbatim."""
    text = str(output or "").strip()
    if text.startswith("{"):
        with contextlib.suppress(ValueError):
            data = json.loads(text)
            if isinstance(data, dict) and data.get("error"):
                text = str(data["error"]).strip()
    lowered = text.lower()
    for prefix in ("sir, ", "errore:", "error:", "errore ", "error "):
        if lowered.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    return text.rstrip(".") or "unknown error"


def _smoke(path: Path, meta: dict, smoke_args: dict | None) -> tuple[bool, str]:
    """Run the candidate once in the sandbox. Crashes and timeouts always fail it; an error-looking answer fails it
    only when the plugin declared sample arguments (a plugin without ``example`` is only checked for crashing)."""
    declared = smoke_args is not None or isinstance(meta.get("example"), dict)
    args = dict(smoke_args if smoke_args is not None else meta.get("example") or {})
    probe = SimpleNamespace(requires_keys=list(meta.get("requires_keys") or []), host_info=bool(meta.get("host_info")))
    args = _inject_runtime_context(probe, args)
    python = None
    if meta.get("dependencies"):
        venv_py = plugin_deps.venv_python()
        python = str(venv_py) if venv_py else None
    try:
        output = plugin_sandbox.run_sandboxed(str(path), args, timeout=SMOKE_TIMEOUT_SEC, python=python,
                                              restricted=True, allowed_hosts=meta.get("allowed_hosts"))
    except plugin_sandbox.SandboxTimeout:
        return False, f"{TIMEOUT_MARKER}: killed after {SMOKE_TIMEOUT_SEC:.0f}s during the smoke test"
    except plugin_sandbox.SandboxError as exc:
        return False, f"smoke test crashed: {exc}"
    if declared and _looks_like_error(output):
        return False, f"smoke test returned an error: {str(output)[:300]}"
    return True, str(output or "")[:200]


# --------------------------------------------------------------------------- API keys
def _missing_keys(meta: dict) -> list[str]:
    return [k for k in meta.get("requires_keys") or [] if env_secrets.find_key(k) is None]


def _ask_config(player, name: str, description: str, key: str) -> None:
    purpose = " ".join(str(description).split())[:60] or name
    _say(player, f"Ho creato un plugin per {purpose}, mi serve la chiave {key}. Vuoi fornirla ora?")
    ask = getattr(player, "plugin_ask_config", None)
    if not callable(ask):
        return

    def on_submit(value, _name=name, _key=key):
        def work():
            result = configure_plugin(_name, _key, value)
            if result.get("ok") and result.get("status") == "active":
                _say(player, f"Plugin {_name} attivato.")
            elif result.get("ok"):
                _say(player, f"Chiave salvata per {_name}.")
            else:
                _say(player, f"Non sono riuscito ad attivare {_name}: {result.get('error', 'errore')}")
        threading.Thread(target=work, daemon=True, name=f"plugin-config-{_name}").start()

    with contextlib.suppress(Exception):
        ask(name, key, on_submit)


def configure_plugin(plugin_name, key_name, key_value, player=None) -> dict:
    """Store an API key in ``~/.jarvis/env`` (base64) and, when a draft was waiting for it, test and activate it."""
    name, key = str(plugin_name or "").strip(), str(key_name or "").strip()
    with _LOCK:
        ctx = _ctx(name)
        entry = ctx.entry
        if entry is None or entry.get("status") == "removed":
            return {"ok": False, "error": f"no auto-generated plugin named '{name}'"}
        if key not in (entry.get("requires_keys") or []):
            return {"ok": False, "error": f"'{name}' does not declare the key '{key}' (declared: {entry.get('requires_keys')})"}
        try:
            env_secrets.save_key(key, key_value)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        _audit("configured", name, key=key)  # the value is never logged
        pending = next((v for v in reversed(entry["versions"]) if v["status"] == "draft" and v.get("awaiting_keys")), None)
        if pending is None:
            return {"ok": True, "plugin": name, "saved": True, "status": entry.get("status"),
                    "message": f"Chiave {key} salvata in ~/.jarvis/env."}
        return _retry_draft(ctx, entry, pending, player)


def _retry_draft(ctx: _Ctx, entry: dict, pending: dict, player) -> dict:
    """Re-validate a stored draft and run it through test -> activation again."""
    name = ctx.name
    try:
        source = (ctx.vdir / pending["file"]).read_text(encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"draft is unreadable: {exc}"}
    result = validate_plugin_source(source, name, known_plugins=plugin_manifest.auto_generated_names(ctx.folder))
    if not result.ok or result.plugin is None:
        return {"ok": False, "error": "draft no longer passes validation: " + result.message()}
    deps = list(result.plugin.get("dependencies") or [])
    if deps:
        installed = plugin_deps.ensure_dependencies(deps)
        if not installed.ok:
            return {"ok": False, "plugin": name, "status": "draft",
                    "error": f"dependency install failed: {installed.error}", "alternatives": installed.alternatives}
    return _finish(ctx, entry, pending, source, result.plugin, player, None)


def retest_plugin(plugin_name, player=None) -> dict:
    """Run the smoke test again without recreating the plugin: on the newest draft (a failed smoke test, or one waiting
    for dependencies) and, if it passes, activate it. With no draft it re-checks the live version and changes nothing."""
    name = str(plugin_name or "").strip()
    with _LOCK:
        ctx = _ctx(name)
        entry, error = _need_entry(ctx)
        if error:
            return error
        pending = next((v for v in reversed(entry["versions"]) if v["status"] == "draft"), None)
        if pending is not None:
            _audit("retest", name, version=pending["version"], target="draft")
            return _retry_draft(ctx, entry, pending, player)
        live = _live(ctx)
        if live is None or not ctx.target.exists():
            return {"ok": False, "error": f"'{name}' has no draft to retest and no active version"}
        try:
            source = ctx.target.read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": f"plugin file is unreadable: {exc}"}
        result = validate_plugin_source(source, name, known_plugins=plugin_manifest.auto_generated_names(ctx.folder))
        if not result.ok or result.plugin is None:
            return {"ok": False, "error": "plugin no longer passes validation: " + result.message()}
        passed, detail = _smoke(ctx.target, result.plugin, None)
        _audit("retest", name, version=live["version"], target="active", passed=passed)
        if not passed:
            return {"ok": False, "plugin": name, "status": "active", "version": live["version"],
                    "error": f"smoke test failed: {detail}"}
        return {"ok": True, "plugin": name, "status": "active", "version": live["version"], "smoke": detail}


# --------------------------------------------------------------------------- create / promote
def _promote(ctx: _Ctx, entry: dict, vrec: dict, source: str, meta: dict) -> dict:
    """Make the tested candidate the live plugin; keeps the old file if the registry refuses the new one."""
    previous = ctx.target.read_bytes() if ctx.target.exists() else None
    updated = previous is not None
    _atomic_write(ctx.target, source)
    if ctx.registry is not None:
        loaded = ctx.registry.reload_all_auto_generated()
        if ctx.name not in loaded:
            record = next((r for r in ctx.registry._all_records if r.file == str(ctx.target)), None)
            error = record.error if record else "unknown loading error"
            if previous is None:
                ctx.target.unlink(missing_ok=True)
            else:
                ctx.target.write_bytes(previous)
            ctx.registry.reload_all_auto_generated()
            _move(ctx, vrec, "draft", f"load failed: {error}")
            entry["last_error"] = f"plugin not loaded: {error}"
            _refresh(entry)
            ctx.commit()
            _audit("load_failed", ctx.name, error=error)
            return {"ok": False, "plugin": ctx.name, "status": "draft", "error": f"plugin not loaded: {error}"}
    for old in entry["versions"]:
        if old is not vrec and old["status"] == "active":
            _move(ctx, old, "deprecated", f"replaced by {vrec['version']}")
    final = f"v{vrec['version']}.py"
    with contextlib.suppress(OSError):
        os.replace(ctx.vdir / vrec["file"], ctx.vdir / final)
        vrec["file"] = final
    vrec["error"] = ""
    vrec.pop("awaiting_keys", None)
    _move(ctx, vrec, "active", "smoke test passed")
    entry.update(description=str(meta.get("description", "")).strip() or entry["description"],
                 dependencies=list(meta.get("dependencies") or []), requires_keys=list(meta.get("requires_keys") or []),
                 host_info=bool(meta.get("host_info")), allowed_hosts=meta.get("allowed_hosts"), failures=0,
                 last_error="")
    _refresh(entry)
    ctx.commit()
    _audit("loaded", ctx.name, path=str(ctx.target), version=vrec["version"])
    declared = ctx.registry.get_record(ctx.name) if ctx.registry is not None else None
    if ctx.registry is None:
        message = "Plugin salvato; sarà caricato al prossimo avvio."
    else:
        message = (
            f"Plugin '{ctx.name}' v{vrec['version']} testato, attivato e caricato in {ctx.target}. Usalo subito con "
            f"self_extension action='call_plugin' plugin_name='{ctx.name}' arguments_json='{{...}}'; "
            "diventerà un tool nativo alla prossima riconnessione della sessione."
        )
    return {
        "ok": True, "plugin": ctx.name, "path": str(ctx.target), "loaded": ctx.registry is not None,
        "updated": updated, "status": "active", "version": vrec["version"],
        "parameters": declared.parameters if declared else {}, "message": message,
    }


def _finish(ctx: _Ctx, entry: dict, vrec: dict, source: str, meta: dict, player, smoke_args: dict | None) -> dict:
    """draft -> (waiting for keys) -> testing -> smoke test -> active | draft."""
    missing = _missing_keys(meta)
    if missing:
        vrec["awaiting_keys"] = missing
        entry["last_error"] = f"waiting for API key: {', '.join(missing)}"
        _refresh(entry)
        ctx.commit()
        _ask_config(player, ctx.name, entry["description"], missing[0])
        return {
            "ok": False, "plugin": ctx.name, "status": "draft", "needs_config": missing,
            "error": f"API key required: {', '.join(missing)}",
            "message": (f"Il plugin '{ctx.name}' è in bozza finché non viene fornita la chiave {missing[0]}: "
                        f"action='configure' plugin_name='{ctx.name}' key_name='{missing[0]}' key_value='...'."),
        }
    vrec.pop("awaiting_keys", None)
    task_queue.report_progress(75, "Smoke test")
    _move(ctx, vrec, "testing", "smoke test")
    path = ctx.vdir / vrec["file"]
    passed, detail = _smoke(path, meta, smoke_args)
    if not passed:
        _move(ctx, vrec, "draft", detail)
        vrec["error"] = entry["last_error"] = detail[:300]
        _refresh(entry)
        ctx.commit()
        _audit("smoke_failed", ctx.name, version=vrec["version"], error=detail[:300], draft=vrec["file"])
        live = entry.get("active_version")
        return {
            "ok": False, "plugin": ctx.name, "status": "draft", "version": vrec["version"], "draft_file": str(path),
            "error": f"smoke test failed, plugin NOT activated: {detail}",
            "active_version": live,
            "hint": "Fix the code and call create_plugin again" + (f"; v{live} stays active." if live else "."),
        }
    _audit("smoke_passed", ctx.name, version=vrec["version"], output=detail[:120])
    task_queue.report_progress(90, "Attivazione")
    return _promote(ctx, entry, vrec, source, meta)


def _parse_options(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    with contextlib.suppress(ValueError, TypeError):
        data = json.loads(raw) if str(raw or "").strip() else {}
        if isinstance(data, dict):
            return data
    return {}


def _render(kind: str, name: str, desc: str, version: str, options: dict) -> str:
    return render_template(
        kind, name, desc, version=version, base_url=str(options.get("base_url", "")),
        api_key_name=str(options.get("api_key_name", "")), api_key_param=str(options.get("api_key_param", "")),
        use_bs4=bool(options.get("use_bs4")),
    )


def create_plugin(plugin_name, description, code, player=None, *, template=None, template_options=None,
                  smoke_args=None) -> dict:
    name = str(plugin_name or "").strip()
    desc = str(description or "").strip()
    source = code if isinstance(code, str) else ""
    digest = hashlib.sha256(source.encode("utf-8", "replace")).hexdigest()[:16]
    if not NAME_RE.match(name):
        _audit("rejected", name, reason="invalid name", sha256=digest, description=desc[:300])
        return {"ok": False, "error": "plugin_name must be snake_case: lowercase letters/digits/underscore, 3-41 chars, starting with a letter."}
    with _LOCK:
        return _create_locked(_ctx(name), desc, source, digest, player, template, _parse_options(template_options),
                              smoke_args if isinstance(smoke_args, dict) else None)


def _create_locked(ctx: _Ctx, desc: str, source: str, digest: str, player, template, options: dict,
                   smoke_args: dict | None) -> dict:
    name = ctx.name
    entry = ctx.entry
    kind = None
    task_queue.report_progress(10, "Generazione e validazione del codice")
    if not source.strip():
        kind = str(template or (entry or {}).get("template") or choose_template(desc)).strip().lower()
        if kind not in KINDS:
            return {"ok": False, "error": f"unknown template '{kind}' (available: {', '.join(KINDS)})"}
        if not desc and entry is None:
            return {"ok": False, "error": "give a description (or code) so a template can be chosen"}
        options = {**((entry or {}).get("template_options") or {}), **options}
        desc = desc or (entry or {}).get("description", name)
        source = _render(kind, name, desc, _pick_version(entry, None), options)

    known = plugin_manifest.auto_generated_names(ctx.folder)
    result = validate_plugin_source(source, name, known_plugins=known, require_network_declaration=True)
    if not result.ok:
        _audit("rejected", name, errors=result.errors, sha256=digest, description=desc[:300])
        return {
            "ok": False,
            "error": "plugin rejected by security validation: " + result.message(),
            "errors": result.errors,
            "hint": "Fix the listed problems and call create_plugin again with the complete code.",
        }
    meta = result.plugin or {}

    problem = _collision(name, ctx.registry)
    if problem:
        _audit("rejected", name, reason=problem, sha256=digest, description=desc[:300])
        return {"ok": False, "error": problem}
    try:
        resolve_safe_path(ctx.target, allow_plugin_dir=True)
        ctx.folder.mkdir(parents=True, exist_ok=True)
    except (PermissionError, OSError) as exc:
        _audit("rejected", name, reason=f"path: {exc}", sha256=digest)
        return {"ok": False, "error": f"cannot write the plugin: {exc}"}

    notes: list[str] = []
    dep_failure = None
    deps = list(meta.get("dependencies") or [])
    task_queue.report_progress(30, "Dipendenze" if deps else "Controlli di sicurezza superati")
    if deps:
        installed = plugin_deps.ensure_dependencies(deps)
        if not installed.ok:
            _audit("deps_failed", name, failed=installed.failed, error=installed.error)
            if kind == "web_scraper":  # the stdlib html.parser variant needs no dependency
                options = {**options, "use_bs4": False}
                source = _render(kind, name, desc, _pick_version(entry, None), options)
                result = validate_plugin_source(source, name, known_plugins=known)
                meta = result.plugin or {}
                notes.append(f"dipendenza {', '.join(installed.failed)} non installabile: uso {installed.alternatives[0]}")
            else:
                dep_failure = installed

    declared = meta.get("version") if isinstance(meta.get("version"), str) else None
    version = _pick_version(entry, declared)
    updated = ctx.target.exists()
    _say(player, SPOKEN_NOTICE)

    if entry is None or entry.get("status") == "removed":
        old_entry = entry
        entry = plugin_manifest.new_entry(
            name, desc or str(meta.get("description", "")), template=kind, dependencies=meta.get("dependencies") or [],
            requires_keys=meta.get("requires_keys") or [], host_info=bool(meta.get("host_info")),
            allowed_hosts=meta.get("allowed_hosts"))
        if old_entry is not None:  # re-created after removal: keep the history
            entry["created"] = old_entry.get("created", entry["created"])
            entry["versions"] = list(old_entry.get("versions", []))
        ctx.manifest["plugins"][name] = entry
    if kind:
        entry["template"], entry["template_options"] = kind, options
    if desc:
        entry["description"] = desc
    vrec = {"version": version, "status": "new", "ts": plugin_manifest.now(), "file": _draft_file(ctx), "sha256": digest,
            "error": ""}
    entry["versions"].append(vrec)
    try:
        _atomic_write(ctx.vdir / vrec["file"], source)
    except OSError as exc:
        entry["versions"].remove(vrec)
        _audit("rejected", name, reason=f"write failed: {exc}", sha256=digest)
        return {"ok": False, "error": f"cannot write the plugin: {exc}"}
    _audit("updated" if updated else "created", name, path=str(ctx.vdir / vrec["file"]), sha256=digest,
           description=desc[:300], version=version, template=kind)
    _move(ctx, vrec, "draft", "created")
    task_queue.report_progress(60, "Codice salvato in bozza")

    if dep_failure is not None:
        vrec["error"] = entry["last_error"] = f"dependency install failed: {dep_failure.error}"[:300]
        _refresh(entry)
        ctx.commit()
        return {
            "ok": False, "plugin": name, "status": "draft", "version": version, "error": entry["last_error"],
            "alternatives": dep_failure.alternatives,
            "hint": "Rewrite the plugin with " + "; ".join(dep_failure.alternatives) + ", then call create_plugin again.",
        }
    outcome = _finish(ctx, entry, vrec, source, meta, player, smoke_args)
    if notes:
        outcome["notes"] = notes
    return outcome


# --------------------------------------------------------------------------- management actions
def _live(ctx: _Ctx) -> dict | None:
    entry = ctx.entry
    return next((v for v in reversed(entry["versions"]) if v["status"] == "active"), None) if entry else None


def _need_entry(ctx: _Ctx) -> tuple[dict | None, dict | None]:
    entry = ctx.entry
    if entry is None or entry.get("status") == "removed":
        return None, {"ok": False, "error": f"no auto-generated plugin named '{ctx.name}' (use action='list')"}
    return entry, None


def _unload(ctx: _Ctx) -> None:
    ctx.target.unlink(missing_ok=True)
    if ctx.registry is not None:
        ctx.registry.unload_auto_generated(ctx.name)


def _blocked_by_dependents(ctx: _Ctx, force: bool) -> dict | None:
    """Refusal when other active plugins import this one (they would break); ``force`` overrides it."""
    dependents = plugin_manifest.dependents_of(ctx.folder, ctx.name)
    if not dependents or force:
        return None
    return {"ok": False, "plugin": ctx.name, "dependents": dependents,
            "error": (f"'{ctx.name}' is imported by active plugins: {', '.join(dependents)}. Deprecate or remove them "
                      "first, or pass force=true to break them on purpose.")}


def _cascade_deprecate(ctx: _Ctx, forced: bool) -> list[str]:
    """After a forced removal, deprecate everything that imported the plugin (transitively): they can only crash."""
    if not forced:
        return []
    done: list[str] = []
    pending = [ctx.name]
    while pending:
        parent = pending.pop()
        for child in plugin_manifest.dependents_of(ctx.folder, parent):
            if child in done or child == ctx.name:
                continue
            child_ctx = _ctx(child)
            child_live = _live(child_ctx)
            if child_live is None or child_ctx.entry is None:
                continue
            _unload(child_ctx)
            _move(child_ctx, child_live, "deprecated", f"dependency '{parent}' was force-removed")
            child_ctx.entry["last_error"] = f"dependency '{parent}' was force-removed"
            _refresh(child_ctx.entry)
            child_ctx.commit()
            _audit("cascade_deprecated", child, dependency=parent)
            done.append(child)
            pending.append(child)
    return done


def deprecate_plugin(plugin_name, force=False) -> dict:
    with _LOCK:
        ctx = _ctx(str(plugin_name or "").strip())
        entry, error = _need_entry(ctx)
        if error:
            return error
        live = _live(ctx)
        if live is None:
            return {"ok": False, "error": f"'{ctx.name}' has no active version to deprecate"}
        if (refusal := _blocked_by_dependents(ctx, bool(force))):
            return refusal
        _unload(ctx)
        _move(ctx, live, "deprecated", "deprecated by request")
        _refresh(entry)
        ctx.commit()
        _audit("deprecated", ctx.name, version=live["version"])
        result = {"ok": True, "plugin": ctx.name, "status": "deprecated", "version": live["version"],
                  "message": "Plugin disattivato; 'rollback' lo riattiva."}
        if cascaded := _cascade_deprecate(ctx, bool(force)):
            result["cascaded"] = cascaded
            result["message"] += f" Deprecati anche i plugin che lo importavano: {', '.join(cascaded)}."
        return result


def rollback_plugin(plugin_name, version=None, player=None) -> dict:
    """Bring back the previous (deprecated) version; the current one is deprecated."""
    with _LOCK:
        ctx = _ctx(str(plugin_name or "").strip())
        entry, error = _need_entry(ctx)
        if error:
            return error
        live = _live(ctx)
        wanted = str(version or "").strip()
        candidates = [v for v in entry["versions"] if v["status"] == "deprecated" and (not wanted or v["version"] == wanted)]
        if not candidates:
            return {"ok": False, "error": f"no deprecated version of '{ctx.name}' to restore" + (f" ({wanted})" if wanted else "")}
        target = candidates[-1]
        try:
            source = (ctx.vdir / target["file"]).read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": f"version {target['version']} is unreadable: {exc}"}
        result = validate_plugin_source(source, ctx.name, known_plugins=plugin_manifest.auto_generated_names(ctx.folder))
        if not result.ok:
            return {"ok": False, "error": "that version no longer passes validation: " + result.message()}
        previous = ctx.target.read_bytes() if ctx.target.exists() else None
        _atomic_write(ctx.target, source)
        if ctx.registry is not None and ctx.name not in ctx.registry.reload_all_auto_generated():
            if previous is None:
                ctx.target.unlink(missing_ok=True)
            else:
                ctx.target.write_bytes(previous)
            ctx.registry.reload_all_auto_generated()
            return {"ok": False, "error": f"version {target['version']} could not be loaded"}
        if live is not None:
            _move(ctx, live, "deprecated", f"rollback to {target['version']}")
        _move(ctx, target, "active", "rollback")
        _refresh(entry)
        ctx.commit()
        _audit("rolled_back", ctx.name, to_version=target["version"], from_version=live["version"] if live else None)
        return {"ok": True, "plugin": ctx.name, "status": "active", "version": target["version"],
                "rolled_back_from": live["version"] if live else None}


def _remove_plugin(name: str, force=False) -> dict:
    if not NAME_RE.match(name):
        return {"ok": False, "error": "invalid plugin_name"}
    with _LOCK:
        ctx = _ctx(name)
        entry = ctx.entry
        if not ctx.target.exists() and (entry is None or entry.get("status") == "removed"):
            return {"ok": False, "error": f"no auto-generated plugin named '{name}'"}
        if (refusal := _blocked_by_dependents(ctx, bool(force))):
            return refusal
        _unload(ctx)
        if entry is not None:
            for vrec in entry["versions"]:
                if vrec["status"] != "removed":
                    _move(ctx, vrec, "removed", "removed by request")
            _refresh(entry)
            ctx.commit()
        _audit("removed", name, path=str(ctx.target))
        result = {"ok": True, "plugin": name, "removed": True}
        if cascaded := _cascade_deprecate(ctx, bool(force)):
            result["cascaded"] = cascaded
        return result


def upgrade_plugin(plugin_name, description, code, player=None, template_options=None) -> dict:
    """Regenerate a plugin from a new prompt: new ``code``, or its template re-rendered with the new description."""
    name = str(plugin_name or "").strip()
    with _LOCK:
        entry, error = _need_entry(_ctx(name))
        if error:
            return error
        if not str(code or "").strip() and not entry.get("template"):
            return {"ok": False, "error": "this plugin was written from custom code: pass the new 'code' to upgrade it"}
        previous = entry.get("active_version")
        result = create_plugin(name, description or entry.get("description"), code, player=player,
                               template_options=template_options)
        _audit("upgrade", name, previous=previous, ok=bool(result.get("ok")))
        if not result.get("ok"):
            result.setdefault("note", f"v{previous} is still active" if previous else "no version is active")
        return result


def inspect_plugin(plugin_name, version=None) -> dict:
    ctx = _ctx(str(plugin_name or "").strip())
    entry, error = _need_entry(ctx)
    if error:
        return error
    wanted = str(version or "").strip()
    if wanted:
        vrec = next((v for v in reversed(entry["versions"]) if v["version"] == wanted), None)
    else:
        vrec = _live(ctx) or entry["versions"][-1]
    if vrec is None:
        return {"ok": False, "error": f"unknown version '{wanted}'"}
    try:
        source = (ctx.vdir / vrec["file"]).read_text(encoding="utf-8")
    except OSError:
        source = ctx.target.read_text(encoding="utf-8") if ctx.target.exists() else ""
    return {"ok": True, "plugin": ctx.name, "version": vrec["version"], "status": vrec["status"], "source": source,
            "manifest": {k: v for k, v in entry.items() if k not in ("versions", "template_options")},
            "versions": [{"version": v["version"], "status": v["status"], "file": v["file"]} for v in entry["versions"]]}


def list_plugins() -> dict:
    ctx = _ctx("")
    plugins = [
        {"name": n, "version": e.get("version"), "status": e.get("status"), "description": e.get("description", ""),
         "requires_keys": e.get("requires_keys", []), "dependencies": e.get("dependencies", []),
         "allowed_hosts": e.get("allowed_hosts")}
       for n, e in sorted(ctx.manifest["plugins"].items()) if e.get("status") != "removed"
    ]
    listed = {p["name"] for p in plugins}
    for name in sorted(ctx.registry.auto_generated_names() if ctx.registry else []):
        if name not in listed:  # written before the manifest existed
            record = ctx.registry.get_record(name)
            plugins.append({"name": name, "version": None, "status": "active", "description": record.description,
                            "requires_keys": [], "dependencies": []})
    return {"ok": True, "plugins": plugins}


def _call_plugin(name: str, arguments_json) -> dict:
    registry = get_active_registry()
    if registry is None or name not in registry.auto_generated_names():
        return {"ok": False, "error": f"'{name}' is not an active auto-generated plugin (use action='list')."}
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
    deprecated = _record_outcome(name, _is_crash(name, output))
    if TIMEOUT_MARKER in str(output):
        _audit("killed", name, reason="watchdog timeout")
        return _with_deprecation({"ok": False, "plugin": name, "error": f"Plugin failed with error: {TIMEOUT_MARKER}",
                                  "instruction": _REPORT_ERROR_HINT}, deprecated)
    if _looks_like_error(output):
        detail = _error_detail(output)
        _audit("call_failed", name, error=detail[:300])
        return _with_deprecation({"ok": False, "plugin": name, "error": f"Plugin failed with error: {detail}",
                                  "instruction": _REPORT_ERROR_HINT}, deprecated)
    return {"ok": True, "plugin": name, "result": output}


MAX_CONSECUTIVE_CRASHES = 3


def _is_crash(name: str, output) -> bool:
    """A crash is the plugin dying (exception, watchdog kill, sandbox refusal); an error it reports itself is not."""
    text = str(output)
    return TIMEOUT_MARKER in text or text.startswith(f"Sir, the '{name}' plugin failed")


def _record_outcome(name: str, crashed: bool) -> bool:
    """Count consecutive crashes; the live version is deprecated after MAX_CONSECUTIVE_CRASHES. True if that happened."""
    with _LOCK:
        ctx = _ctx(name)
        entry, live = ctx.entry, _live(ctx)
        if entry is None or live is None:
            return False
        count = int(entry.get("failures") or 0)
        if not crashed:
            if count:
                entry["failures"] = 0
                ctx.commit()
            return False
        entry["failures"] = count + 1
        if entry["failures"] < MAX_CONSECUTIVE_CRASHES:
            ctx.commit()
            return False
        _unload(ctx)
        _move(ctx, live, "deprecated", f"auto-deprecated after {entry['failures']} consecutive crashes")
        entry["last_error"] = f"auto-deprecated after {entry['failures']} consecutive crashes"
        _refresh(entry)
        ctx.commit()
        _audit("auto_deprecated", name, version=live["version"], crashes=entry["failures"])
        return True


def _with_deprecation(result: dict, deprecated: bool) -> dict:
    if deprecated:
        result["auto_deprecated"] = True
        result["note"] = (f"The plugin crashed {MAX_CONSECUTIVE_CRASHES} times in a row and was deprecated: tell the user; "
                          "action='rollback' restores a previous version, action='upgrade' fixes it.")
    return result


QUEUE_WAIT_S = 120.0  # a create/smoke-test normally ends well within this; longer ones keep running in the queue


def _queued(label: str, func, *args, **kwargs) -> dict:
    """Create/upgrade through the central job queue (visible in the HUD); the caller still gets the final result."""
    name = str(args[0] or "").strip() if args else ""

    def job():
        result = func(*args, **kwargs)
        if isinstance(result, dict):
            task_queue.mark_job(ok=bool(result.get("ok")), error=None if result.get("ok") else str(result.get("error", "")),
                                output=str(_docs_path(_ctx(name).folder)) if result.get("ok") and name else None)
        return result

    job_ref, done = task_queue.run_job_blocking(f"{label} {name}".strip(), job, wait=QUEUE_WAIT_S, kind="plugin",
                                                key=f"plugin:{name}" if name else None, timeout=600,
                                                player=kwargs.get("player"))
    if not done:
        return {"ok": True, "queued": True, "job_id": job_ref.id, "plugin": name,
                "message": f"La creazione del plugin '{name}' è in coda/in corso in background (vedi coda lavori)."}
    if isinstance(job_ref.result, dict):
        return job_ref.result
    return {"ok": False, "error": job_ref.error or "plugin job did not return a result"}


def _truthy(value) -> bool:
    return value is True or str(value).strip().lower() in ("1", "true", "yes", "si", "sì")


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "create_plugin").strip().lower()
    name = str(params.get("plugin_name") or "").strip()
    try:
        if action == "create_plugin":
            smoke = params.get("arguments_json")
            return _json(_queued(
                "Plugin", create_plugin, name, params.get("description"), params.get("code"), player=player,
                template=params.get("template"), template_options=params.get("template_options"),
                smoke_args=_parse_options(smoke) if smoke else None))
        if action == "upgrade":
            return _json(_queued("Upgrade plugin", upgrade_plugin, name, params.get("description"), params.get("code"),
                                 player=player, template_options=params.get("template_options")))
        if action == "configure":
            return _json(configure_plugin(name, params.get("key_name"), params.get("key_value"), player=player))
        if action in ("list", "list_plugins"):
            return _json(list_plugins())
        if action == "inspect":
            return _json(inspect_plugin(name, params.get("version")))
        if action == "retest":
            return _json(_queued("Retest plugin", retest_plugin, name, player=player))
        if action == "deprecate":
            return _json(deprecate_plugin(name, force=_truthy(params.get("force"))))
        if action == "rollback":
            return _json(rollback_plugin(name, params.get("version"), player=player))
        if action == "reload":
            registry = get_active_registry()
            loaded = registry.reload_all_auto_generated() if registry else []
            _audit("reload", "*", loaded=loaded)
            return _json({"ok": True, "loaded": loaded})
        if action == "call_plugin":
            return _json(_call_plugin(name, params.get("arguments_json") or params.get("arguments")))
        if action == "remove_plugin":
            return _json(_remove_plugin(name, force=_truthy(params.get("force"))))
    except Exception as exc:  # noqa: BLE001 - the Live session must never see a traceback
        _audit("error", name or "*", action=action, error=f"{type(exc).__name__}: {exc}")
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return _json({"ok": False, "error": f"unknown action '{action}'", "actions": ACTIONS})
