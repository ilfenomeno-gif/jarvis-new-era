"""Static safety gate for plugins written by the model itself (auto-extension).

The code is only parsed with ``ast``, never executed here. The policy is an allowlist of harmless
stdlib imports plus an explicit denylist of dangerous modules and builtins, so that a new, unlisted
module is refused by default. Passing this gate is necessary but not sufficient: auto-generated
plugins are also forced to run in the subprocess sandbox (``core.plugin_sandbox``).
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

MAX_CODE_CHARS = 20_000
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")

DANGEROUS_MODULES = frozenset({
    "os", "subprocess", "sys", "shutil", "socket", "ctypes", "importlib", "builtins", "pickle", "marshal",
    "multiprocessing", "threading", "signal", "pty", "tempfile", "pathlib", "io", "glob", "webbrowser",
    "smtplib", "ftplib", "telnetlib", "http.server", "socketserver", "code", "codeop", "runpy", "pkgutil",
    "inspect", "gc", "winreg", "msvcrt", "asyncio", "concurrent", "posix", "nt", "fileinput", "zipfile",
    "tarfile", "sqlite3", "requests", "httpx", "paramiko",
    # Timing/threading primitives are banned so generated code cannot sleep, spawn workers or fight the watchdog.
    "time", "_thread", "sched", "timeit",
})
# Roots of modules a generated plugin may import (urllib instead of requests: no extra dependency).
ALLOWED_MODULES = frozenset({
    "json", "re", "math", "cmath", "datetime", "calendar", "zoneinfo", "urllib", "html", "xml",
    "collections", "itertools", "functools", "operator", "string", "textwrap", "decimal", "fractions",
    "statistics", "random", "hashlib", "hmac", "base64", "binascii", "uuid", "typing", "dataclasses",
    "enum", "difflib", "unicodedata", "csv", "numbers", "copy", "heapq", "bisect", "locale", "__future__",
})
ALLOWED_DOTTED = frozenset({"urllib.request", "urllib.parse", "urllib.error", "html.parser", "html.entities",
                            "xml.etree.ElementTree", "xml.etree", "collections.abc"})
# Third-party packages a plugin may declare in PLUGIN["dependencies"] (pip name -> import roots). Vetted and parse-only:
# anything else, e.g. `requests`, stays blocked (urllib covers HTTP without an extra dependency).
OPTIONAL_DEPENDENCIES: dict[str, tuple[str, ...]] = {"beautifulsoup4": ("bs4",)}
ALTERNATIVES: dict[str, str] = {
    "requests": "urllib.request (stdlib) instead of requests",
    "httpx": "urllib.request (stdlib) instead of httpx",
    "beautifulsoup4": "html.parser (stdlib) instead of beautifulsoup4",
    "bs4": "html.parser (stdlib) instead of beautifulsoup4",
}
COMPOSITION_PREFIX = "plugins.auto_generated"
KEY_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
HOST_RE = re.compile(r"^(\*|(\*\.)?[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?)$")
MAX_ALLOWED_HOSTS = 20
VERSION_RE = re.compile(r"^\d+(\.\d+){0,2}$")
FORBIDDEN_CALLS = frozenset({
    "eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "dir", "memoryview", "exit", "quit", "help",
})
_FORMAT_INTROSPECTION_RE = re.compile(r"\{[^{}]*__")
# Names that expose a dangerous module or file-writing helper through an *allowed* one (urllib.request.os,
# json.codecs, datetime.sys...) or act as getattr with a string (operator.attrgetter). Compared without leading
# underscores, so `_os` and `__os` are covered as well.
FORBIDDEN_ATTRS = frozenset({
    "os", "sys", "io", "subprocess", "shutil", "socket", "ctypes", "importlib", "builtins", "pathlib", "tempfile",
    "glob", "codecs", "posix", "nt", "ntpath", "posixpath", "genericpath", "thread", "modules", "winreg", "msvcrt",
    "attrgetter", "methodcaller", "urlretrieve", "urlcleanup", "urlopener", "fancyurlopener", "filehandler",
    "ftphandler",
})
# Jarvis' own credentials: a plugin may never ask the loader to inject them.
CORE_KEY_NAMES = frozenset({
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "OLLAMA_API_KEY", "TAVILY_API_KEY",
    "BRAVE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LLM_API_KEY", "TRIPO_API_KEY", "HUE_API_KEY",
    "GITHUB_TOKEN", "GH_TOKEN", "HF_TOKEN", "HUGGINGFACE_TOKEN", "AWS_SECRET_ACCESS_KEY", "AZURE_API_KEY",
})


def _forbidden_attr(name: str) -> bool:
    return name.lstrip("_").lower() in FORBIDDEN_ATTRS


@dataclass
class GuardResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    plugin: dict | None = None

    def message(self) -> str:
        return "; ".join(self.errors)


def _import_error(module: str, extra_roots: frozenset = frozenset(), known_plugins: frozenset = frozenset(),
                  own_name: str | None = None) -> str | None:
    root = module.split(".")[0]
    if module == COMPOSITION_PREFIX or module.startswith(COMPOSITION_PREFIX + "."):
        parts = module.split(".")
        target = parts[2] if len(parts) > 2 else ""
        if len(parts) != 3 or target not in known_plugins or target == own_name:
            return (f"import '{module}' is not allowed: only other auto-generated plugins "
                    "(listed in manifest.json with auto_generated=true) can be imported")
        return None
    if module in DANGEROUS_MODULES or root in DANGEROUS_MODULES:
        return f"dangerous import '{module}' is blocked"
    if root in extra_roots:
        return None
    if any(root in roots for roots in OPTIONAL_DEPENDENCIES.values()):
        return f"import '{module}' requires its package in PLUGIN[\"dependencies\"]"
    if root not in ALLOWED_MODULES:
        return f"import '{module}' is not in the allowed module list"
    if root in {"urllib", "html", "xml", "collections"} and module != root and module not in ALLOWED_DOTTED:
        return f"import '{module}' is not in the allowed module list"
    return None


def _check_node(node: ast.AST, errors: list[str], extra_roots: frozenset = frozenset(),
                known_plugins: frozenset = frozenset(), own_name: str | None = None) -> None:
    line = getattr(node, "lineno", "?")
    if isinstance(node, ast.Import):
        for alias in node.names:
            if (err := _import_error(alias.name, extra_roots, known_plugins, own_name)):
                errors.append(f"line {line}: {err}")
    elif isinstance(node, ast.ImportFrom):
        if node.level:
            errors.append(f"line {line}: relative imports are blocked")
        elif node.module == COMPOSITION_PREFIX:  # from plugins.auto_generated import other_plugin
            for alias in node.names:
                if (err := _import_error(f"{COMPOSITION_PREFIX}.{alias.name}", extra_roots, known_plugins, own_name)):
                    errors.append(f"line {line}: {err}")
        elif node.module and (err := _import_error(node.module, extra_roots, known_plugins, own_name)):
            errors.append(f"line {line}: {err}")
        if node.module != COMPOSITION_PREFIX:
            for alias in node.names:
                if _forbidden_attr(alias.name):
                    errors.append(f"line {line}: importing '{alias.name}' is blocked")
    elif isinstance(node, ast.Name):
        if node.id in FORBIDDEN_CALLS:
            errors.append(f"line {line}: use of '{node.id}' is blocked")
        elif node.id.startswith("__") and node.id.endswith("__") and node.id not in {"__name__", "__future__"}:
            errors.append(f"line {line}: dunder name '{node.id}' is blocked")
    elif isinstance(node, ast.Attribute):
        if node.attr.startswith("__") and node.attr.endswith("__") and node.attr != "__name__":
            errors.append(f"line {line}: dunder attribute '{node.attr}' is blocked")
        elif node.attr in {"system", "popen", "spawn", "startfile", "check_output", "check_call"}:
            errors.append(f"line {line}: attribute '{node.attr}' is blocked")
        elif _forbidden_attr(node.attr):
            errors.append(f"line {line}: attribute '{node.attr}' is blocked (it exposes a dangerous module or helper)")
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        value = node.value.strip().lower()
        if value.startswith("file:"):
            errors.append(f"line {line}: file: URLs are blocked (plugins must not read local files)")
        if _FORMAT_INTROSPECTION_RE.search(node.value):
            errors.append(f"line {line}: format strings may not reach dunder attributes")
    elif isinstance(node, (ast.Global, ast.Nonlocal)):
        errors.append(f"line {line}: global/nonlocal statements are blocked")


def _plugin_literal(tree: ast.Module) -> tuple[dict | None, str | None]:
    node = None
    for stmt in tree.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            if stmt.value is not None and any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in targets):
                node = stmt.value
    if node is None:
        return None, "missing PLUGIN = {...} constant"
    try:
        meta = ast.literal_eval(node)
    except (ValueError, SyntaxError) as exc:
        return None, f"PLUGIN must be a static literal dict ({exc})"
    if not isinstance(meta, dict):
        return None, "PLUGIN must be a dict"
    return meta, None


def _declared_dependencies(meta: dict | None, errors: list[str]) -> frozenset:
    """Import roots unlocked by PLUGIN["dependencies"]; unknown packages are reported."""
    deps = (meta or {}).get("dependencies")
    if deps is None:
        return frozenset()
    if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
        errors.append('PLUGIN["dependencies"] must be a list of package names')
        return frozenset()
    roots: set[str] = set()
    for dep in deps:
        if dep in OPTIONAL_DEPENDENCIES:
            roots.update(OPTIONAL_DEPENDENCIES[dep])
        else:
            hint = ALTERNATIVES.get(dep)
            errors.append(f"dependency '{dep}' is not allowed" + (f" (use {hint})" if hint else
                          f" (allowed: {', '.join(sorted(OPTIONAL_DEPENDENCIES))})"))
    return frozenset(roots)


def _check_extra_meta(meta: dict, errors: list[str]) -> None:
    version = meta.get("version")
    if version is not None and (not isinstance(version, str) or not VERSION_RE.match(version)):
        errors.append('PLUGIN["version"] must look like "1.0" or "1.2.3"')
    keys = meta.get("requires_keys")
    if keys is not None and (not isinstance(keys, list) or not all(isinstance(k, str) and KEY_NAME_RE.match(k) for k in keys)):
        errors.append('PLUGIN["requires_keys"] must be a list of UPPER_SNAKE_CASE names such as "OPENWEATHER_API_KEY"')
    else:
        reserved = sorted(k for k in keys or [] if k in CORE_KEY_NAMES)
        if reserved:
            errors.append(f"PLUGIN[\"requires_keys\"] may not ask for Jarvis' own credentials: {', '.join(reserved)}")
    if meta.get("host_info") is not None and not isinstance(meta["host_info"], bool):
        errors.append('PLUGIN["host_info"] must be true or false')
    if meta.get("example") is not None and not isinstance(meta["example"], dict):
        errors.append('PLUGIN["example"] must be a dict of sample parameters')
    hosts = meta.get("allowed_hosts")
    if hosts is not None and (not isinstance(hosts, list) or len(hosts) > MAX_ALLOWED_HOSTS
                              or not all(isinstance(h, str) and HOST_RE.match(h) for h in hosts)):
        errors.append('PLUGIN["allowed_hosts"] must be a list of up to 20 host names such as "api.example.com", '
                      '"*.example.com" or "*" (any public host)')


def uses_network(tree: ast.AST) -> bool:
    """True when the source imports the HTTP client (``urllib.request`` / ``from urllib import request``)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.startswith("urllib.request") for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("urllib.request"):
            return True
        if isinstance(node, ast.ImportFrom) and node.module == "urllib" and any(a.name == "request" for a in node.names):
            return True
    return False


def validate_plugin_source(code: str, plugin_name: str | None = None, *,
                           known_plugins: frozenset | set | None = None,
                           require_network_declaration: bool = False) -> GuardResult:
    """Return ``GuardResult(ok=True, plugin=<PLUGIN dict>)`` only when the source is safe and well-formed.

    ``known_plugins`` are the names of existing auto-generated plugins this one may import
    (``from plugins.auto_generated import <name>``); without it composition is refused.
    ``require_network_declaration`` (used for newly written plugins; older ones stay loadable) demands
    ``PLUGIN["allowed_hosts"]`` from any plugin that imports the HTTP client.
    """
    if not isinstance(code, str) or not code.strip():
        return GuardResult(False, ["code is empty"])
    if len(code) > MAX_CODE_CHARS:
        return GuardResult(False, [f"code is too long ({len(code)} > {MAX_CODE_CHARS} characters)"])
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return GuardResult(False, [f"syntax error at line {exc.lineno}: {exc.msg}"])

    errors: list[str] = []
    meta, meta_error = _plugin_literal(tree)
    extra_roots = _declared_dependencies(meta, errors)
    known = frozenset(known_plugins or ())
    own = plugin_name or (meta or {}).get("name")
    for node in ast.walk(tree):
        _check_node(node, errors, extra_roots, known, own)

    if meta_error:
        errors.append(meta_error)
    elif meta is not None:
        _check_extra_meta(meta, errors)
        name = meta.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            errors.append("PLUGIN['name'] must be lowercase letters/digits/underscore, 3-41 chars, starting with a letter")
        elif plugin_name and name != plugin_name:
            errors.append(f"PLUGIN['name'] ('{name}') must equal plugin_name ('{plugin_name}')")
        if not isinstance(meta.get("description"), str) or not meta["description"].strip():
            errors.append("PLUGIN['description'] is missing or empty")
        params = meta.get("parameters", {"type": "OBJECT", "properties": {}})
        if not isinstance(params, dict) or params.get("type") != "OBJECT":
            errors.append("PLUGIN['parameters'] must be a dict with \"type\": \"OBJECT\"")
        if meta.get("sandboxed") is False:
            errors.append("PLUGIN['sandboxed'] cannot be False for auto-generated plugins")
        if require_network_declaration and "allowed_hosts" not in meta and uses_network(tree):
            errors.append('this plugin uses the network: declare PLUGIN["allowed_hosts"] = ["api.example.com"] '
                          '(or ["*"] when the target is only known at run time)')

    run_defs = [s for s in tree.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == "run"]
    if not run_defs:
        errors.append("missing top-level def run(parameters)")
    elif isinstance(run_defs[-1], ast.AsyncFunctionDef):
        errors.append("run() must be a plain def, not async")
    elif not run_defs[-1].args.args and not run_defs[-1].args.vararg:
        errors.append("run() must accept the parameters dict as first argument")

    errors = list(dict.fromkeys(errors))
    return GuardResult(not errors, errors, meta if not errors else None)
