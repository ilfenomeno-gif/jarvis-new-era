"""
Plugin discovery, validation, collision detection, and dispatch.

Discovery runs once (JarvisLive.__init__ calls discover_plugins()); the resulting
PluginRegistry is cached for the process lifetime. Enable/disable state is re-read
from config on every call to get_tool_declarations() / run() / list_for_ui(), so
toggling a plugin does not require restarting the app or re-importing anything.
"""
from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import logging
import os
import re
import sys
import threading
import tomllib
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from core import plugin_manifest
from core.guardrails import resolve_safe_path
from core.plugin_guard import validate_plugin_source
from kernel.metrics import get_kernel_metrics

AUTO_GENERATED_DIRNAME = "auto_generated"
_ACTIVE_REGISTRY: PluginRegistry | None = None


def get_plugin_enabled(name: str) -> bool:
    """Lazy wrapper avoiding a top-level core -> memory import cycle."""
    from memory.config_manager import get_plugin_enabled as _get_plugin_enabled

    return _get_plugin_enabled(name)

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}

# Parallel tool calls must not observe a plugin module that another thread is still executing.
_LOAD_LOCK = threading.RLock()


@dataclass
class PluginRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    run: Callable | None = None
    file: str = ""
    valid: bool = False
    error: str = ""
    start: Callable | None = None
    stop: Callable | None = None
    extra_tool_declarations: Callable | None = None
    run_extra_tool: Callable | None = None
    sandboxed: bool = True    # Default safe sandbox; explicit PLUGIN["sandboxed"]=False runs in-process
    requires_keys: list = field(default_factory=list)   # API keys injected as parameters["_config"] (auto-generated only)
    host_info: bool = False   # injects a psutil snapshot as parameters["_system"] (auto-generated only)
    dependencies: list = field(default_factory=list)
    allowed_hosts: list | None = None   # network hosts an auto-generated plugin may reach; None = legacy (any public)
    _loaded: bool = False


class PluginRegistry:
    def __init__(
        self,
        plugins: dict[str, PluginRecord],
        logger: Callable[[str], None],
        reserved_tool_names: set[str] | None = None,
    ):
        self._plugins = plugins          # name -> PluginRecord, VALID entries only
        self._all_records: list[PluginRecord] = []   # valid + invalid, for UI listing
        self._logger = logger
        self._reserved_tool_names = set(reserved_tool_names or ()) | set(plugins)
        self._extra_tool_routes: dict[str, PluginRecord] = {}
        self._extra_tools_loaded: set[str] = set()
        self._extra_declarations_cache: dict[str, list[dict]] = {}
        self.auto_dir: Path | None = None
        self._auto_names: set[str] = set()

    # -- auto-generated (model-written) plugins ------------------------------
    def auto_generated_names(self) -> set[str]:
        return set(self._auto_names)

    def get_record(self, name: str) -> PluginRecord | None:
        return self._plugins.get(name)

    def load_auto_generated(self, directory: Path | None = None) -> list[str]:
        """Scan the auto-generated folder, re-validate each file and register the safe ones.

        Registered plugins are always sandboxed: they run in the throwaway subprocess worker
        (which imports the file by path with importlib.util.spec_from_file_location), so the
        generated code never executes inside the assistant process.
        """
        folder = Path(directory) if directory is not None else self.auto_dir
        if folder is None or not folder.is_dir():
            return []
        loaded: list[str] = []
        with _LOAD_LOCK:
            for path in sorted(folder.glob("*.py")):
                if path.name.startswith(("_", ".")):
                    continue
                rec = _validate_auto_generated(path, known_plugins=plugin_manifest.auto_generated_names(folder))
                if rec.valid and rec.name in self._reserved_tool_names:
                    rec = PluginRecord(name=rec.name, file=str(path), error=f"Name '{rec.name}' collides with a built-in tool.")
                elif rec.valid and rec.name in self._plugins and rec.name not in self._auto_names:
                    rec = PluginRecord(name=rec.name, file=str(path), error=f"Name '{rec.name}' already used by another plugin.")
                self._all_records = [r for r in self._all_records if r.file != rec.file]
                self._all_records.append(rec)
                if rec.valid:
                    self._plugins[rec.name] = rec
                    self._auto_names.add(rec.name)
                    loaded.append(rec.name)
                    self._logger(f"Auto-generated plugin loaded: {rec.name} ({path.name})")
                else:
                    self._logger(f"Auto-generated plugin rejected: {path.name} — {rec.error}")
        return loaded

    def unload_auto_generated(self, name: str) -> bool:
        with _LOAD_LOCK:
            if name not in self._auto_names:
                return False
            rec = self._plugins.pop(name, None)
            self._auto_names.discard(name)
            if rec is not None:
                self._all_records = [r for r in self._all_records if r is not rec and r.file != rec.file]
            return True

    def reload_all_auto_generated(self, directory: Path | None = None) -> list[str]:
        """Forget every auto-generated plugin and load the folder again (hot reload, no restart)."""
        with _LOAD_LOCK:
            for name in list(self._auto_names):
                self.unload_auto_generated(name)
            return self.load_auto_generated(directory)
    # GEV lifecycle hook
    def start_all(self) -> None:
        """Start plugin lifecycle hooks in discovery order."""
        logger = logging.getLogger(__name__)
        for name, rec in self._plugins.items():
            try:
                if not rec.sandboxed and not rec._loaded and rec.file and get_plugin_enabled(name):
                    self._ensure_loaded(rec)
                if not callable(rec.start):
                    continue
                rec.start()
            except Exception as exc:
                self._logger(f"Plugin '{name}' failed during start(): {exc}")
                logger.warning(
                    "Plugin '%s' failed during start(): %s",
                    name,
                    exc,
                    exc_info=True,
                )

    # GEV lifecycle hook
    def stop_all(self, timeout: float = 5.0) -> None:
        """Stop plugin lifecycle hooks in reverse order within a time limit."""
        hooks = [
            (name, rec.stop)
            for name, rec in reversed(self._plugins.items())
            if callable(rec.stop)
        ]
        if not hooks:
            return

        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plugin-stop")
        futures = [(name, executor.submit(stop)) for name, stop in hooks]
        try:
            done, _ = wait(
                [future for _, future in futures],
                timeout=max(0.0, timeout),
            )
            for name, future in futures:
                if future not in done:
                    future.cancel()
                    self._logger(
                        f"Plugin '{name}' stop timed out after {timeout:.1f} seconds."
                    )
                    continue
                try:
                    future.result()
                except Exception as exc:
                    self._logger(f"Plugin '{name}' failed during stop(): {exc}")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    # -- called by main.py at LiveConnectConfig build time --
    def get_tool_declarations(self) -> list[dict]:
        decls = []
        for name, rec in self._plugins.items():
            if get_plugin_enabled(name):
                decls.append({
                    "name": rec.name,
                    "description": rec.description,
                    "parameters": rec.parameters,
                })
                decls.extend(self._load_extra_tool_declarations(rec))
        return decls

    def has(self, name: str) -> bool:
        if name in self._plugins:
            return True
        self._load_all_extra_tool_declarations()
        return name in self._extra_tool_routes

    def _ensure_loaded(self, rec: PluginRecord) -> None:
        if rec._loaded or rec.sandboxed or not rec.file:
            return
        with _LOAD_LOCK:
            self._load_module(rec)

    def _load_module(self, rec: PluginRecord) -> None:
        if rec._loaded:
            return
        if rec.run is not None:
            rec._loaded = True
            return
        path = Path(rec.file)
        module_name = f"plugins.{path.stem}" if path.parent.name == "plugins" else f"jarvis_plugin_{path.stem}"
        module = sys.modules.get(module_name)
        if module is None:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise ImportError("could not build import spec")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(module_name, None)
                raise
        run_fn = getattr(module, "run", None)
        if not callable(run_fn):
            raise RuntimeError("Missing callable run(parameters, ...) function.")
        start_fn = getattr(module, "start", None)
        stop_fn = getattr(module, "stop", None)
        extra_tools_fn = getattr(module, "get_extra_tool_declarations", None)
        run_extra_fn = getattr(module, "run_extra_tool", None)
        rec.run = run_fn
        rec.start = start_fn if callable(start_fn) else None
        rec.stop = stop_fn if callable(stop_fn) else None
        rec.extra_tool_declarations = extra_tools_fn if callable(extra_tools_fn) else None
        rec.run_extra_tool = run_extra_fn if callable(run_extra_fn) else None
        rec._loaded = True

    # -- called by main.py from _execute_tool's else branch --
    def run(self, name: str, parameters: dict, player=None, session_memory=None) -> str:
        rec = self._plugins.get(name)
        extra_tool_name = None
        if rec is None:
            self._load_all_extra_tool_declarations()
            rec = self._extra_tool_routes.get(name)
            if rec is not None:
                extra_tool_name = name
        if rec is None or not rec.valid:
            return f"Plugin '{name}' is not available."
        if not get_plugin_enabled(rec.name):
            plugin_name = rec.name
            return f"The '{plugin_name}' plugin is currently disabled."
        try:
            if not rec.sandboxed:
                self._ensure_loaded(rec)
            if extra_tool_name is not None and callable(rec.run_extra_tool):
                return rec.run_extra_tool(
                    extra_tool_name,
                    parameters,
                    player=player,
                ) or "Done."
            if rec.sandboxed:
                # Run in a separate process over declarative JSON IPC. The
                # plugin module is never imported here; player/session_memory
                # (live Qt objects) do not cross the process boundary.
                from core import plugin_sandbox
                from core.plugin_sandbox import SandboxError, SandboxTimeout, run_sandboxed
                timeout = (plugin_sandbox.AUTO_GENERATED_TIMEOUT_SEC if rec.name in self._auto_names
                           else plugin_sandbox.DEFAULT_TIMEOUT_SEC)
                python = None
                is_auto = rec.name in self._auto_names
                if is_auto:
                    parameters = _inject_runtime_context(rec, parameters)
                    if rec.dependencies:
                        from core import plugin_deps
                        venv_py = plugin_deps.venv_python()
                        python = str(venv_py) if venv_py else None
                try:
                    return run_sandboxed(rec.file, parameters, timeout=timeout, python=python, restricted=is_auto,
                                         allowed_hosts=rec.allowed_hosts if is_auto else None) or "Done."
                except SandboxTimeout:
                    self._logger(f"Plugin '{rec.name}' killed after {timeout:.0f}s watchdog timeout")
                    return f"Sir, Plugin execution timed out: '{rec.name}' was killed after {timeout:.0f}s."
                except SandboxError as exc:
                    self._logger(f"Plugin '{rec.name}' sandbox error: {exc}")
                    return f"Sir, the '{rec.name}' plugin failed: {exc}"
            return _call_run(rec.run, parameters, player, session_memory) or "Done."
        except Exception as e:
            self._logger(f"Plugin '{rec.name}' crashed during run(): {e}")
            traceback.print_exc()
            return f"Sir, the '{rec.name}' plugin failed: {e}"

    def _load_all_extra_tool_declarations(self) -> None:
        for rec in self._plugins.values():
            if get_plugin_enabled(rec.name):
                self._load_extra_tool_declarations(rec)

    def _load_extra_tool_declarations(self, rec: PluginRecord) -> list[dict]:
        if rec.name in self._extra_tools_loaded:
            return [
                declaration
                for declaration in self._extra_declarations_cache.get(rec.name, [])
            ]
        if not rec.sandboxed and not rec._loaded and rec.file and get_plugin_enabled(rec.name):
            try:
                self._ensure_loaded(rec)
            except Exception as exc:
                self._logger(f"Plugin '{rec.name}' failed to load extra tools: {exc}")
                return []
        provider = rec.extra_tool_declarations
        if not callable(provider):
            self._extra_tools_loaded.add(rec.name)
            self._cache_extra_declarations(rec.name, [])
            return []

        try:
            declarations = provider()
        except Exception as exc:
            self._logger(
                f"Plugin '{rec.name}' could not provide extra tools: {exc}"
            )
            return []
        if not isinstance(declarations, list):
            self._logger(
                f"Plugin '{rec.name}' returned invalid extra tool declarations."
            )
            return []

        accepted = []
        for declaration in declarations:
            if (
                not isinstance(declaration, dict)
                or not isinstance(declaration.get("name"), str)
                or not _NAME_RE.match(declaration["name"])
                or not isinstance(declaration.get("description"), str)
                or not declaration["description"].strip()
                or not isinstance(declaration.get("parameters"), dict)
                or declaration["parameters"].get("type") != "OBJECT"
            ):
                self._logger(
                    f"Plugin '{rec.name}' returned a malformed extra tool declaration."
                )
                continue
            tool_name = declaration["name"]
            if tool_name in self._reserved_tool_names or tool_name in self._extra_tool_routes:
                self._logger(
                    f"Plugin '{rec.name}' extra tool '{tool_name}' collides with another tool."
                )
                continue
            self._extra_tool_routes[tool_name] = rec
            accepted.append({
                "name": tool_name,
                "description": declaration["description"].strip(),
                "parameters": declaration["parameters"],
            })

        self._extra_tools_loaded.add(rec.name)
        self._cache_extra_declarations(rec.name, accepted)
        return accepted

    def _cache_extra_declarations(self, name: str, declarations: list[dict]) -> None:
        self._extra_declarations_cache[name] = declarations

    # -- called by ui.py's Plugin Manager overlay --
    def list_for_ui(self) -> list[dict]:
        out = []
        for rec in self._all_records:
            out.append({
                "name": rec.name,
                "description": rec.description,
                "file": rec.file,
                "valid": rec.valid,
                "error": rec.error,
                "enabled": get_plugin_enabled(rec.name) if rec.valid else False,
            })
        return out


def _inject_runtime_context(rec: PluginRecord, parameters: dict) -> dict:
    """Hand an auto-generated plugin what its sandbox cannot read itself: declared API keys and host metrics.

    Only the keys named in ``PLUGIN["requires_keys"]`` are passed; the reserved ``_config`` / ``_system``
    parameters can never be supplied by the caller.
    """
    params = {k: v for k, v in dict(parameters or {}).items() if k not in ("_config", "_system")}
    if rec.requires_keys:
        from core import env_secrets
        found = {k: env_secrets.find_key(k) for k in rec.requires_keys}
        params["_config"] = {k: hit[0] for k, hit in found.items() if hit}
    if rec.host_info:
        params["_system"] = _system_snapshot()
    return params


def _disk_snapshot(psutil) -> dict:
    """Usage of the drive that holds the project; empty when it cannot be read (the plugin then reports it)."""
    try:
        usage = psutil.disk_usage(str(Path(__file__).resolve().anchor or "/"))
    except Exception:  # noqa: BLE001 - a missing drive must not hide CPU/RAM
        return {}
    return {"disk_total_gb": round(usage.total / 2**30, 2), "disk_free_gb": round(usage.free / 2**30, 2),
            "disk_percent": usage.percent}


def _system_snapshot() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        net = psutil.net_io_counters()
        disk = _disk_snapshot(psutil)
        return {
            **disk,
            "cpu_percent": psutil.cpu_percent(interval=0.2), "cpu_count": psutil.cpu_count(logical=True),
            "ram_total_gb": round(vm.total / 2**30, 2), "ram_available_gb": round(vm.available / 2**30, 2),
            "ram_percent": vm.percent,
            "net_sent_mb": round(net.bytes_sent / 2**20, 1) if net else 0.0,
            "net_recv_mb": round(net.bytes_recv / 2**20, 1) if net else 0.0,
        }
    except Exception as exc:  # noqa: BLE001 - psutil missing or denied: the plugin reports it
        return {"error": f"{type(exc).__name__}: {exc}"}


def _validate_auto_generated(path: Path, known_plugins: frozenset | set | None = None) -> PluginRecord:
    """Re-run the security gate on a stored file (it may have been edited since creation)."""
    try:
        result = validate_plugin_source(path.read_text(encoding="utf-8"), path.stem, known_plugins=known_plugins)
    except (OSError, UnicodeDecodeError) as exc:
        return PluginRecord(name=path.stem, file=str(path), error=f"unreadable: {exc}")
    if not result.ok or result.plugin is None:
        return PluginRecord(name=path.stem, file=str(path), error=f"blocked by security validation: {result.message()}")
    meta = result.plugin
    return PluginRecord(
        name=meta["name"],
        description=meta["description"].strip(),
        parameters=meta.get("parameters") or dict(_DEFAULT_PARAMS),
        file=str(path),
        valid=True,
        sandboxed=True,
        requires_keys=list(meta.get("requires_keys") or []),
        host_info=bool(meta.get("host_info")),
        dependencies=list(meta.get("dependencies") or []),
        allowed_hosts=list(meta["allowed_hosts"]) if isinstance(meta.get("allowed_hosts"), list) else None,
    )


def set_active_registry(registry: PluginRegistry | None) -> None:
    global _ACTIVE_REGISTRY
    _ACTIVE_REGISTRY = registry


def get_active_registry() -> PluginRegistry | None:
    return _ACTIVE_REGISTRY


def load_auto_generated(registry: PluginRegistry | None = None, directory: Path | None = None) -> list[str]:
    """Load plugins/auto_generated/*.py into the (active) registry; returns the loaded plugin names."""
    target = registry or _ACTIVE_REGISTRY
    return target.load_auto_generated(directory) if target is not None else []


def reload_all_auto_generated(registry: PluginRegistry | None = None, directory: Path | None = None) -> list[str]:
    """Force a hot reload of every auto-generated plugin; the next tool-declaration build sees the result."""
    target = registry or _ACTIVE_REGISTRY
    return target.reload_all_auto_generated(directory) if target is not None else []


def _call_run(run_fn, parameters, player, session_memory):
    """Invoke run() passing only the kwargs it actually declares (or all of them
    if it has **kwargs), so a minimal `def run(parameters):` plugin still works."""
    sig = inspect.signature(run_fn)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs = {}
    if has_var_kw or "player" in sig.parameters:
        kwargs["player"] = player
    if has_var_kw or "session_memory" in sig.parameters:
        kwargs["session_memory"] = session_memory
    return run_fn(parameters, **kwargs)


def _is_helper_module(path: Path) -> bool:
    """A module with a top-level ``PLUGIN_HELPER = True`` is shared code (not a tool) and is skipped by discovery."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, ValueError):
        return False
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PLUGIN_HELPER" for t in stmt.targets):
            return isinstance(stmt.value, ast.Constant) and stmt.value.value is True
    return False


def _extract_plugin_ast(path: Path) -> tuple[dict | None, bool, str | None]:
    """Parse PLUGIN dict and presence of top-level run() without importing the module."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    plugin_node = None
    has_run = False
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef) and stmt.name == "run":
            has_run = True
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "PLUGIN":
                    plugin_node = stmt.value
        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == "PLUGIN"
            and stmt.value is not None
        ):
            plugin_node = stmt.value
    if plugin_node is None:
        return None, has_run, "Missing PLUGIN dict constant."
    try:
        plugin_meta = ast.literal_eval(plugin_node)
    except (ValueError, SyntaxError) as exc:
        return None, has_run, f"PLUGIN constant must be a static literal dict ({exc})."
    return plugin_meta, has_run, None


def _validate_ast(path: Path) -> PluginRecord:
    """Validate plugin metadata statically via AST; never executes plugin code."""
    filename = str(path)
    plugin_meta, has_run, parse_error = _extract_plugin_ast(path)
    if parse_error:
        return PluginRecord(name=path.stem, file=filename, error=parse_error)
    if not isinstance(plugin_meta, dict):
        return PluginRecord(name=path.stem, file=filename, error="Missing PLUGIN dict constant.")

    name = plugin_meta.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return PluginRecord(
            name=str(name or path.stem),
            file=filename,
            error="PLUGIN['name'] missing or not a valid identifier "
                  "(letters/digits/underscore, must start with letter/underscore).",
        )

    description = plugin_meta.get("description")
    if not isinstance(description, str) or not description.strip():
        return PluginRecord(
            name=name,
            file=filename,
            error="PLUGIN['description'] missing or empty.",
        )

    parameters = plugin_meta.get("parameters", _DEFAULT_PARAMS)
    if not isinstance(parameters, dict) or parameters.get("type") != "OBJECT":
        return PluginRecord(
            name=name,
            file=filename,
            error="PLUGIN['parameters'] must be a dict with \"type\": \"OBJECT\".",
        )

    if not has_run:
        return PluginRecord(
            name=name,
            file=filename,
            error="Missing callable run(parameters, ...) function.",
        )

    return PluginRecord(
        name=name,
        description=description.strip(),
        parameters=parameters,
        file=filename,
        valid=True,
        error="",
        sandboxed=bool(plugin_meta.get("sandboxed", True)),
        _loaded=False,
    )


_DEFAULT_PLUGIN_CACHE = Path(__file__).resolve().parent.parent / "data" / "plugin_ast_cache.json"


def _resolve_plugin_cache_path(cache_path: Path | None) -> Path | None:
    if cache_path is not None:
        return Path(cache_path)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return _DEFAULT_PLUGIN_CACHE


def _read_plugin_cache(path: Path | None) -> dict[str, dict]:
    if path is None or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return dict(data["entries"])
    except (OSError, ValueError):
        pass
    return {}


def _write_plugin_cache(path: Path | None, entries: dict[str, dict]) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"version": 1, "entries": entries}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        pass


def _validate_manifest_toml(manifest_path: Path) -> PluginRecord:
    raw = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    name = str(raw.get("name") or manifest_path.parent.name).strip()
    if not _NAME_RE.match(name):
        return PluginRecord(name=name or manifest_path.parent.name, file=str(manifest_path), error="Invalid plugin name.")
    desc = str(raw.get("description") or "").strip()
    if not desc:
        caps = ", ".join(str(x) for x in (raw.get("capabilities") or ()))
        desc = f"{name} ({caps})" if caps else f"Plugin {name}"
    params = raw.get("parameters") if isinstance(raw.get("parameters"), dict) else dict(_DEFAULT_PARAMS)
    if params.get("type") != "OBJECT":
        params = dict(_DEFAULT_PARAMS)
    entry = str(raw.get("entry") or "plugin:run").strip()
    mod_part, _, _ = entry.partition(":")
    entry_py = manifest_path.parent / f"{mod_part.replace('.', '/')}.py"
    return PluginRecord(
        name=name,
        description=desc,
        parameters=params,
        file=str(entry_py if entry_py.is_file() else manifest_path),
        valid=True,
        error="",
        sandboxed=bool(raw.get("sandboxed", True)),
        _loaded=False,
    )


def discover_plugins(
    plugins_dir: Path,
    core_tool_names: set[str],
    logger: Callable[[str], None] = print,
    *,
    cache_path: Path | None = None,
    auto_dir: Path | None = None,
) -> PluginRegistry:
    """
    Scans plugins_dir for *.py files (skips files starting with '_', e.g. __init__.py,
    _template.py, and any shared-helper modules an author prefixes with '_') as well as
    <name>/manifest.toml directories. Metadata is cached on disk and parsed without
    importing plugin modules in-process.
    """
    try:
        resolve_safe_path(plugins_dir, allow_plugin_dir=True)
    except PermissionError as exc:
        logger(f"Plugin discovery blocked: {exc}")
        return PluginRegistry({}, logger)
    plugins_dir.mkdir(parents=True, exist_ok=True)
    resolved_cache = _resolve_plugin_cache_path(cache_path)
    disk_cache = _read_plugin_cache(resolved_cache)
    new_cache: dict[str, dict] = dict(disk_cache)
    cache_hits = 0
    cache_misses = 0
    valid: dict[str, PluginRecord] = {}
    all_records: list[PluginRecord] = []

    candidates: list[tuple[str, Path]] = []
    for item in sorted(plugins_dir.iterdir(), key=lambda p: p.name):
        if item.name.startswith(("_", ".")):
            continue
        if item.is_dir():
            if (item / "manifest.toml").is_file():
                candidates.append(("toml", item / "manifest.toml"))
            else:
                candidates.append(("dir_no_manifest", item))
        elif item.is_file() and item.suffix.lower() == ".py":
            candidates.append(("py", item))

    for kind, path in candidates:
        cache_key = str(path.resolve())
        try:
            st = path.stat()
            cached = disk_cache.get(cache_key)
            if (
                isinstance(cached, dict)
                and cached.get("mtime_ns") == st.st_mtime_ns
                and cached.get("size") == st.st_size
            ):
                cache_hits += 1
                if cached.get("skip"):
                    continue
                rec = PluginRecord(
                    name=str(cached["name"]),
                    description=str(cached.get("description") or ""),
                    parameters=dict(cached.get("parameters") or _DEFAULT_PARAMS),
                    file=str(cached.get("file") or path),
                    valid=bool(cached.get("valid", False)),
                    error=str(cached.get("error") or ""),
                    sandboxed=bool(cached.get("sandboxed", True)),
                    _loaded=False,
                )
            elif kind == "dir_no_manifest" or (kind == "py" and _is_helper_module(path)):
                cache_misses += 1
                new_cache[cache_key] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size, "skip": True}
                continue
            else:
                cache_misses += 1
                rec = _validate_manifest_toml(path) if kind == "toml" else _validate_ast(path)
                new_cache[cache_key] = {
                    "mtime_ns": st.st_mtime_ns,
                    "size": st.st_size,
                    "name": rec.name,
                    "description": rec.description,
                    "parameters": rec.parameters,
                    "file": rec.file,
                    "valid": rec.valid,
                    "error": rec.error,
                    "sandboxed": rec.sandboxed,
                }

            if rec.valid and rec.name in core_tool_names:
                rec = PluginRecord(
                    name=rec.name,
                    file=path.name,
                    error=f"Name '{rec.name}' collides with a core tool — rejected.",
                )
            elif rec.valid and rec.name in valid:
                other = Path(valid[rec.name].file).name
                rec = PluginRecord(
                    name=rec.name,
                    file=path.name,
                    error=f"Name '{rec.name}' already used by plugin '{other}' — rejected.",
                )

        except Exception as e:
            rec = PluginRecord(
                name=path.stem,
                file=path.name,
                error=f"Failed to load: {e}",
            )
            traceback.print_exc()

        all_records.append(rec)
        if rec.valid:
            valid[rec.name] = rec
            logger(f"Plugin loaded: {rec.name} ({path.name})")
        else:
            logger(f"Plugin rejected: {path.name} — {rec.error}")

    if cache_misses > 0 or len(new_cache) != len(disk_cache):
        _write_plugin_cache(resolved_cache, new_cache)

    get_kernel_metrics().record_discovery(
        kind="plugins",
        discovered=len(valid),
        imported_at_boot=sum(1 for r in valid.values() if r._loaded),
        cache_hits=cache_hits,
        cache_misses=cache_misses,
    )

    registry = PluginRegistry(valid, logger, reserved_tool_names=core_tool_names)
    registry._all_records = all_records
    registry.auto_dir = Path(auto_dir) if auto_dir is not None else plugins_dir / AUTO_GENERATED_DIRNAME
    registry.load_auto_generated()
    logger(f"Plugin discovery complete: {len(valid)} active, "
           f"{len(all_records) - len(valid)} rejected, {len(all_records)} total.")
    return registry
