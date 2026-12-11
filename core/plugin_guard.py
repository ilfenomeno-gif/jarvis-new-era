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
FORBIDDEN_CALLS = frozenset({
    "eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "dir", "memoryview", "exit", "quit", "help",
})
_FORMAT_INTROSPECTION_RE = re.compile(r"\{[^{}]*__")


@dataclass
class GuardResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    plugin: dict | None = None

    def message(self) -> str:
        return "; ".join(self.errors)


def _import_error(module: str) -> str | None:
    root = module.split(".")[0]
    if module in DANGEROUS_MODULES or root in DANGEROUS_MODULES:
        return f"dangerous import '{module}' is blocked"
    if root not in ALLOWED_MODULES:
        return f"import '{module}' is not in the allowed module list"
    if root in {"urllib", "html", "xml", "collections"} and module != root and module not in ALLOWED_DOTTED:
        return f"import '{module}' is not in the allowed module list"
    return None


def _check_node(node: ast.AST, errors: list[str]) -> None:
    line = getattr(node, "lineno", "?")
    if isinstance(node, ast.Import):
        for alias in node.names:
            if (err := _import_error(alias.name)):
                errors.append(f"line {line}: {err}")
    elif isinstance(node, ast.ImportFrom):
        if node.level:
            errors.append(f"line {line}: relative imports are blocked")
        elif node.module and (err := _import_error(node.module)):
            errors.append(f"line {line}: {err}")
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


def validate_plugin_source(code: str, plugin_name: str | None = None) -> GuardResult:
    """Return ``GuardResult(ok=True, plugin=<PLUGIN dict>)`` only when the source is safe and well-formed."""
    if not isinstance(code, str) or not code.strip():
        return GuardResult(False, ["code is empty"])
    if len(code) > MAX_CODE_CHARS:
        return GuardResult(False, [f"code is too long ({len(code)} > {MAX_CODE_CHARS} characters)"])
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return GuardResult(False, [f"syntax error at line {exc.lineno}: {exc.msg}"])

    errors: list[str] = []
    for node in ast.walk(tree):
        _check_node(node, errors)

    meta, meta_error = _plugin_literal(tree)
    if meta_error:
        errors.append(meta_error)
    elif meta is not None:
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

    run_defs = [s for s in tree.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == "run"]
    if not run_defs:
        errors.append("missing top-level def run(parameters)")
    elif isinstance(run_defs[-1], ast.AsyncFunctionDef):
        errors.append("run() must be a plain def, not async")
    elif not run_defs[-1].args.args and not run_defs[-1].args.vararg:
        errors.append("run() must accept the parameters dict as first argument")

    errors = list(dict.fromkeys(errors))
    return GuardResult(not errors, errors, meta if not errors else None)
