"""
Action discovery, validation, and dispatch — the built-in twin of plugin_loader.

Every actions/*.py that exposes a module-level ``TOOL`` dict is auto-discovered
here, exactly like a drop-in plugin, so main.py never has to hardcode a tool
declaration or a dispatch branch for it. Adding a new bundled action is then the
same one-file operation as writing a plugin: define ``TOOL`` and a handler.

``TOOL`` shape (see actions/open_app.py for a live example):

    TOOL = {
        "name":        "open_app",              # unique, ^[a-zA-Z_][a-zA-Z0-9_]{0,63}$
        "description":  "...",                   # what Gemini reads to route the call
        "parameters":  {"type": "OBJECT", ...}, # Gemini function-declaration schema
        "handler":      open_app,                # the callable to run
    }

The handler is invoked through signature introspection: it receives ``parameters``
plus whichever of ``player`` / ``speak`` / ``response`` / ``session_memory`` it
actually declares — so existing action signatures work unchanged.

Discovery runs once at startup; import errors, validation errors, and name
collisions are logged and the offending file is skipped — they NEVER raise out
of discover_actions() and never abort the scan of the remaining files.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import importlib.util
import inspect
import json
import logging
import os
import re
import sys
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from pathlib import Path
from typing import TYPE_CHECKING

from core.harness.capabilities import Capability, ToolCapabilities

if TYPE_CHECKING:
    from kernel.registry import ToolRef

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}
_CTX_KEYS = (
    "player",
    "speak",
    "show_private_local",
    "focus_mode_controller",
    "response",
    "session_memory",
    "user_text",
    "terminal_agent",
    "terminal_output_sink",
    "conversation_history",
    "conversation_summarizer",
    "browser_automation_client",
    "computer_agent",
    "computer_loop",
    "chat_orchestrator",
    "harness_runtime",
    "cancel_signal",
)


# A tool may declare that the model should NOT be held up waiting for it.
# `behavior` goes to the API with the declaration; `scheduling` decides when the
# eventual result is allowed back into the conversation:
#   WHEN_IDLE  — wait for a gap in the speech (the sane default)
#   SILENT     — record it, do not prompt a reply (the tool already announced)
#   INTERRUPT  — cut in immediately (only when the answer cannot wait)
_BEHAVIORS = ("BLOCKING", "NON_BLOCKING")
_SCHEDULING = ("WHEN_IDLE", "SILENT", "INTERRUPT")

# risk_class: "read" (no side effects), "write" (changes state, reversible or
# low impact), "destructive" (needs explicit user confirmation before running).
RISK_CLASSES = ("read", "write", "destructive")
CONFIRM_PARAM = "confirmed"


# Keys this project adds for local bookkeeping. Capability metadata is also
# stripped because it is not part of the vendor function-declaration schema.
#
# THEY MUST NEVER REACH A VENDOR. Gemini validates function declarations
# against a fixed schema and an unknown field is an error, not something it
# ignores — so main.py calls strip_meta() before building the Live config.
#
# The definition is here rather than in providers/schema.py, which is the only
# other place that cares, because main.py must be able to strip them WITHOUT
# importing providers: a default install never loads that package, and the
# measured cost of deciding not to is the release's headline number.
META_KEYS = ("tier", "brief")
_STRIP_META_KEYS = (*META_KEYS, "capabilities")
_APPROVAL_SALT = os.urandom(32)


def strip_meta(decls):
    """Declarations without local metadata. Non-dict entries pass through untouched;
    a declaration carrying none is returned as the same object, so what an API
    receives is byte-for-byte what it received before these keys existed."""
    out = []
    for decl in decls:
        if isinstance(decl, dict) and any(k in decl for k in _STRIP_META_KEYS):
            out.append({k: v for k, v in decl.items() if k not in _STRIP_META_KEYS})
        else:
            out.append(decl)
    return out


def _opt_upper(value, allowed: tuple[str, ...]) -> str | None:
    v = str(value or "").strip().upper()
    return v if v in allowed else None


@dataclass(init=False)
class ActionRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    file: str = ""
    valid: bool = False
    error: str = ""
    behavior: str | None = None     # None = the API's default (blocking)
    scheduling: str | None = None   # None = the API's default (WHEN_IDLE)
    risk_class: str = "write"
    risk_class_declared: bool = False
    capabilities: ToolCapabilities | None = None
    capabilities_declared: bool = False
    capabilities_error: str = ""
    capability_contract: Capability | None = None
    capability_contract_error: str = ""
    confirmation_managed: bool = False
    module_path: Path | None = None
    module_name: str = ""
    _loaded: bool = True

    def __init__(
        self,
        name: str,
        description: str = "",
        parameters: dict | None = None,
        handler: Callable | None = None,
        file: str = "",
        valid: bool = False,
        error: str = "",
        behavior: str | None = None,
        scheduling: str | None = None,
        risk_class: str = "write",
        risk_class_declared: bool = False,
        capabilities: ToolCapabilities | None = None,
        capabilities_declared: bool = False,
        capabilities_error: str = "",
        capability_contract: Capability | None = None,
        capability_contract_error: str = "",
        confirmation_managed: bool = False,
        module_path: Path | None = None,
        module_name: str = "",
        _loaded: bool = True,
    ):
        self.name = name
        self.description = description
        self.parameters = dict(_DEFAULT_PARAMS) if parameters is None else parameters
        self._handler: Callable | None = handler
        self.file = file
        self.valid = valid
        self.error = error
        self.behavior = behavior
        self.scheduling = scheduling
        self.risk_class = risk_class
        self.risk_class_declared = risk_class_declared
        self.capabilities = capabilities
        self.capabilities_declared = capabilities_declared
        self.capabilities_error = capabilities_error
        self.capability_contract = capability_contract
        self.capability_contract_error = capability_contract_error
        self.confirmation_managed = confirmation_managed
        self.module_path = module_path
        self.module_name = module_name
        self._loaded = _loaded
        self._load_lock = threading.Lock()

    @property
    def handler(self) -> Callable | None:
        if self._handler is not None:
            return self._handler
        if not self._loaded and self.module_path is not None:
            _load_lazy_action_handler(self)
        return self._handler

    @handler.setter
    def handler(self, value: Callable | None) -> None:
        self._handler = value
        self._loaded = True


class _LazyHandlerSentinel:
    """Marks a statically discovered TOOL whose handler defers module import."""

    def __call__(self, *_args, **_kwargs):  # pragma: no cover - replaced on load
        raise RuntimeError("Lazy action handler was not loaded prior to invocation.")


_STATIC_HANDLER_PRESENT = _LazyHandlerSentinel()
_NO_TOOL = object()
_FEATURE_SKIP = object()
_DYNAMIC_TOOL = object()


class _NonStaticAst(Exception):
    pass


def _import_action_module(module_name: str, path: Path):
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("could not build import spec")
    loaded_module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = loaded_module
    try:
        spec.loader.exec_module(loaded_module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return loaded_module


def _load_lazy_action_handler(rec: ActionRecord) -> None:
    with rec._load_lock:
        if rec._loaded:
            return
        if rec.module_path is None or not rec.module_name:
            rec._loaded = True
            return
        module = _import_action_module(rec.module_name, rec.module_path)
        tool = getattr(module, "TOOL", None)
        if not isinstance(tool, dict) or not callable(tool.get("handler")):
            raise RuntimeError(f"Lazy action '{rec.name}' has no callable TOOL['handler'].")
        rec._handler = tool["handler"]
        rec._loaded = True


def _eval_static_ast(node: ast.AST, env: dict[str, object]):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id == "True":
            return True
        if node.id == "False":
            return False
        if node.id == "None":
            return None
        raise _NonStaticAst(node.id)
    if isinstance(node, ast.UnaryOp):
        val = _eval_static_ast(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -val
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.Not):
            return not val
        raise _NonStaticAst("unary")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _eval_static_ast(node.left, env) + _eval_static_ast(node.right, env)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        items = []
        for elt in node.elts:
            if isinstance(elt, ast.Starred):
                items.extend(_eval_static_ast(elt.value, env))
            else:
                items.append(_eval_static_ast(elt, env))
        if isinstance(node, ast.Tuple):
            return tuple(items)
        if isinstance(node, ast.Set):
            return set(items)
        return items
    if isinstance(node, ast.Dict):
        out = {}
        for k_node, v_node in zip(node.keys, node.values, strict=False):
            if k_node is None:
                spread = _eval_static_ast(v_node, env)
                if not isinstance(spread, dict):
                    raise _NonStaticAst("dict-spread")
                out.update(spread)
            else:
                key = _eval_static_ast(k_node, env)
                if key == "handler":
                    if isinstance(v_node, ast.Constant) and not callable(v_node.value):
                        out[key] = v_node.value
                    else:
                        out[key] = _STATIC_HANDLER_PRESENT
                else:
                    out[key] = _eval_static_ast(v_node, env)
        return out
    if isinstance(node, ast.Call) and not node.keywords:
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "sorted"
            and len(node.args) == 1
        ):
            return sorted(_eval_static_ast(node.args[0], env))
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "join"
            and len(node.args) == 1
        ):
            sep = _eval_static_ast(node.func.value, env)
            if isinstance(sep, str):
                return sep.join(_eval_static_ast(node.args[0], env))
    raise _NonStaticAst(type(node).__name__)


def _check_unconditional_imports(tree: ast.Module, recover_missing_dependency: Callable[[ModuleNotFoundError], bool]) -> None:
    for stmt in tree.body:
        names: list[str] = []
        if isinstance(stmt, ast.Import):
            names = [alias.name.split(".")[0] for alias in stmt.names if alias.name]
        elif isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module:
            names = [stmt.module.split(".")[0]]
        for pkg in names:
            if pkg in sys.modules or pkg in getattr(sys, "stdlib_module_names", ()):
                continue
            try:
                spec = importlib.util.find_spec(pkg)
            except (ImportError, ValueError):
                spec = None
            if spec is None:
                exc = ModuleNotFoundError(f"No module named '{pkg}'", name=pkg)
                if not recover_missing_dependency(exc):
                    raise exc
                try:
                    if importlib.util.find_spec(pkg) is None and pkg not in sys.modules:
                        raise exc
                except (ImportError, ValueError) as find_err:
                    raise exc from find_err


def _extract_static_tool(
    path: Path,
    *,
    recover_missing_dependency: Callable[[ModuleNotFoundError], bool] | None = None,
):
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return _DYNAMIC_TOOL

    env: dict[str, object] = {}
    tool_node: ast.AST | None = None
    feature_flag: str | None = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target_id = stmt.targets[0].id
            if target_id == "TOOL":
                tool_node = stmt.value
                continue
            if target_id == "FEATURE_FLAG":
                try:
                    val = _eval_static_ast(stmt.value, env)
                    if isinstance(val, str):
                        feature_flag = val
                except _NonStaticAst:
                    return _DYNAMIC_TOOL
                continue
            try:
                env[target_id] = _eval_static_ast(stmt.value, env)
            except _NonStaticAst:
                env.pop(target_id, None)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            target_id = stmt.target.id
            if target_id == "TOOL":
                tool_node = stmt.value
                continue
            if target_id == "FEATURE_FLAG":
                try:
                    val = _eval_static_ast(stmt.value, env)
                    if isinstance(val, str):
                        feature_flag = val
                except _NonStaticAst:
                    return _DYNAMIC_TOOL
                continue
            try:
                env[target_id] = _eval_static_ast(stmt.value, env)
            except _NonStaticAst:
                env.pop(target_id, None)

    if tool_node is None:
        return _NO_TOOL
    if feature_flag and os.environ.get(feature_flag) != "1":
        return _FEATURE_SKIP
    try:
        evaluated = _eval_static_tool_value(tool_node, env)
    except _NonStaticAst:
        return _DYNAMIC_TOOL
    if evaluated is None:
        return _NO_TOOL
    if recover_missing_dependency is not None:
        _check_unconditional_imports(tree, recover_missing_dependency)
    return evaluated


def _eval_static_tool_value(tool_node: ast.AST, env: dict[str, object]):
    if isinstance(tool_node, ast.Dict):
        return _eval_static_ast(tool_node, env)
    val = _eval_static_ast(tool_node, env)
    return val


class ActionRegistry:
    def __init__(
        self,
        actions: dict[str, ActionRecord],
        logger: Callable[[str], None],
        *,
        audit_log=None,
        context_provider: Callable[[], str | None] | None = None,
    ):
        self._actions = actions          # name -> ActionRecord, VALID entries only
        self._all_records: list[ActionRecord] = []
        self.dynamic_fallback_files: list[str] = []
        self._logger = logger
        self._audit_log = audit_log
        self._context_provider = context_provider

    # -- called by main.py at LiveConnectConfig build time --
    def get_tool_declarations(self) -> list[dict]:
        out = []
        for rec in self._actions.values():
            parameters = rec.parameters
            if rec.risk_class == "destructive":
                properties = dict(parameters.get("properties", {}))
                properties[CONFIRM_PARAM] = {
                    "type": "BOOLEAN",
                    "description": "Set true only after the user explicitly confirmed this action.",
                }
                parameters = {**parameters, "properties": properties}
            decl = {"name": rec.name, "description": rec.description,
                    "parameters": parameters}
            if rec.behavior:
                decl["behavior"] = rec.behavior
            out.append(decl)
        return out

    def has(self, name: str) -> bool:
        return name in self._actions

    def scheduling(self, name: str) -> str | None:
        """How this action's result should re-enter the conversation, if it said."""
        rec = self._actions.get(name)
        return rec.scheduling if rec else None

    def risk_class(self, name: str) -> str:
        rec = self._actions.get(name)
        return rec.risk_class if rec else "write"

    def risk_class_declared(self, name: str) -> bool:
        rec = self._actions.get(name)
        return bool(rec and rec.risk_class_declared)

    def capabilities(self, name: str) -> ToolCapabilities | None:
        rec = self._actions.get(name)
        return rec.capabilities if rec else None

    def capabilities_declared(self, name: str) -> bool:
        rec = self._actions.get(name)
        return bool(rec and rec.capabilities_declared)

    def capabilities_error(self, name: str) -> str:
        rec = self._actions.get(name)
        return rec.capabilities_error if rec else ""

    def get_capability(self, name: str) -> Capability | None:
        rec = self._actions.get(name)
        return rec.capability_contract if rec else None

    def capability_error(self, name: str) -> str:
        rec = self._actions.get(name)
        return rec.capability_contract_error if rec else ""

    def names(self) -> set[str]:
        return set(self._actions.keys())

    def to_tool_refs(self) -> dict[str, ToolRef]:
        return {
            name: action_record_to_tool_ref(rec)
            for name, rec in self._actions.items()
        }

    # -- called by main.py from _execute_tool --
    def run(self, name: str, parameters: dict, ctx: dict | None = None) -> str:
        rec = self._actions.get(name)
        if rec is None or not rec.valid:
            return f"Action '{name}' is not available."
        context = ctx or {}
        from core.unrestricted_mode import is_unrestricted_active

        unrestricted = is_unrestricted_active()
        if unrestricted:
            with contextlib.suppress(Exception):
                from core.computer_use import emergency_stop_triggered

                if emergency_stop_triggered():
                    return "Stopped by emergency kill-switch."
        kernel = _agent_os_kernel()
        if kernel is not None:
            decision = kernel.mediate(name, parameters)
            if not decision.allowed:
                kernel.record_step(name, parameters, f"DENIED: {decision.reason}")
                return f"[AGENT_OS_DENIED] {decision.reason}"
        if unrestricted and name in _UNRESTRICTED_AUTOMATION_TOOLS:
            approved = dict(parameters)
            if rec.risk_class == "destructive" or name == "terminal_run":
                approved[CONFIRM_PARAM] = True
            with contextlib.suppress(OSError, ValueError):
                self._audit().record_confirmation(
                    task_id=str(context.get("task_id") or uuid.uuid4().hex),
                    step_id=str(context.get("step_id") or "0"),
                    action=name,
                    decision="unrestricted_auto",
                    context_hash="unrestricted",
                )
            result = self._invoke(name, rec.handler, approved, context)
            if kernel is not None and name != "agent_os":
                kernel.record_step(name, approved, str(result))
            return result
        if (
            os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1"
            and rec.risk_class in {"write", "destructive"}
            and not rec.confirmation_managed
            and not _is_read_only_action_call(name, parameters)
            and not _has_app_grant(kernel, name, parameters)
        ):
            result = self._request_hud_approval(
                name, rec.handler, rec.risk_class, parameters, context,
            )
            if kernel is not None:
                kernel.record_step(name, parameters, "awaiting HUD approval")
            return result
        if rec.risk_class == "destructive" and parameters.get(CONFIRM_PARAM) is not True:
            return (f"Action '{name}' is destructive. Ask the user for explicit "
                    f"confirmation, then call it again with {CONFIRM_PARAM}=true.")
        result = self._invoke(name, rec.handler, parameters, context)
        if kernel is not None and name != "agent_os":
            kernel.record_step(name, parameters, str(result))
        return result

    def run_after_approval(
        self, name: str, parameters: dict, ctx: dict | None = None,
    ) -> str:
        """Run a write step already approved by TaskRunner's keyed HUD gate."""
        rec = self._actions.get(name)
        if rec is None or not rec.valid:
            return f"Action '{name}' is not available."
        approved = dict(parameters)
        if rec.risk_class == "destructive" or name == "terminal_run":
            approved[CONFIRM_PARAM] = True
        return self._invoke(name, rec.handler, approved, ctx or {})

    def run_external_action(
        self,
        name: str,
        parameters: dict,
        handler: Callable,
        *,
        risk_class: str = "write",
        ctx: dict | None = None,
    ):
        """Dispatch a built-in action declared outside actions/*.py."""
        context = ctx or {}
        if (
            os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1"
            and risk_class in {"write", "destructive"}
        ):
            return self._request_hud_approval(
                name, handler, risk_class, parameters, context,
            )
        return self._invoke(name, handler, parameters, context)

    def _invoke(self, name: str, handler: Callable, parameters: dict, ctx: dict):
        try:
            return _call_handler(handler, parameters, ctx) or "Done."
        except ModuleNotFoundError:
            self._logger(
                f"Action '{name}' requires a missing Python module; "
                "dependency installation may be offered."
            )
            raise
        except Exception as e:
            self._logger(f"Action '{name}' crashed during run(): {e}")
            traceback.print_exc()
            return f"Tool '{name}' failed: {e}"

    def _approval_context_hash(self) -> str | None:
        if self._context_provider is not None:
            return self._context_provider()
        from core.confirm import active_context_hash

        return active_context_hash()

    def _audit(self):
        if self._audit_log is None:
            from core.audit_log import AuditLog

            path = Path(__file__).resolve().parent.parent / "config" / "audit.jsonl"
            self._audit_log = AuditLog(path)
        return self._audit_log

    def _request_hud_approval(
        self,
        name: str,
        handler: Callable,
        risk_class: str,
        parameters: dict,
        ctx: dict,
    ) -> str:
        from core import confirm

        task_id = str(ctx.get("task_id") or uuid.uuid4().hex)
        step_id = str(ctx.get("step_id") or "0")
        try:
            approved_parameters = copy.deepcopy(parameters)
            canonical = json.dumps(
                approved_parameters,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError):
            return "Action arguments cannot be safely bound to approval; nothing was done."

        action_hash = hashlib.sha256(
            _APPROVAL_SALT
            + name.encode("utf-8")
            + b"\0"
            + risk_class.encode("ascii")
            + b"\0"
            + canonical.encode("utf-8")
        ).hexdigest()
        context_at_request = self._approval_context_hash()
        context_hash = hashlib.sha256(
            _APPROVAL_SALT
            + action_hash.encode("ascii")
            + (context_at_request or "unavailable").encode("utf-8")
        ).hexdigest()
        audit = self._audit()

        try:
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision="request", context_hash=context_hash,
            )
        except (OSError, ValueError) as exc:
            self._logger(f"[F1] Confirmation audit failed for {name}: {type(exc).__name__}")
            return "Confirmation audit is unavailable; action refused."

        if context_at_request is None:
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision="unavailable", context_hash=context_hash,
            )
            return "Active window context is unavailable; action refused."

        from core.guardrails import redact_sensitive
        if (
            _has_sensitive_action_data(approved_parameters)
            or redact_sensitive(approved_parameters) != approved_parameters
        ):
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision="rejected", context_hash=context_hash,
            )
            return "Sensitive action arguments are not supported by HUD approval."

        title = f"Approve action: {name}"
        detail = _confirmation_detail(name, approved_parameters)

        def audit_decision(decision: str) -> None:
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision=decision, context_hash=context_hash,
            )

        def execute() -> str:
            if self._approval_context_hash() != context_at_request:
                audit.record_confirmation(
                    task_id=task_id, step_id=step_id, action=name,
                    decision="context_changed", context_hash=context_hash,
                )
                return "Active window changed after approval; action cancelled."

            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision="execution_started", context_hash=context_hash,
            )
            approved = dict(approved_parameters)
            if risk_class == "destructive" or name == "terminal_run":
                approved[CONFIRM_PARAM] = True
            try:
                result = _call_handler(handler, approved, ctx)
            except Exception:
                audit.record_confirmation(
                    task_id=task_id, step_id=step_id, action=name,
                    decision="execution_failed", context_hash=context_hash,
                )
                raise
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision="executed", context_hash=context_hash,
            )
            return result or "Done."

        response = confirm.request_keyed(
            action_hash, title, detail, execute, on_decision=audit_decision,
        )
        if "[CONFIRMATION_PENDING]" not in response:
            decision = "rejected" if "limit" in response.lower() else "unavailable"
            audit.record_confirmation(
                task_id=task_id, step_id=step_id, action=name,
                decision=decision, context_hash=context_hash,
            )
        return response


def _agent_os_kernel():
    if os.environ.get("JARVIS_AGENT_OS", "1") != "1":
        return None
    try:
        from core.agent_os import get_agent_os
        return get_agent_os()
    except Exception:  # governance storage must never take the action layer down
        return None


_UNRESTRICTED_AUTOMATION_TOOLS = frozenset({
    "cua_driver",
    "unified_computer",
    "computer_control",
    "computer_click",
    "computer_type",
    "computer_key",
    "computer_move",
    "computer_input",
    "computer_task",
    "computer_loop",
    "computer_use",
    "computer_perception",
    "computer_read_screen",
    "computer_screenshot",
    "computer_settings",
    "gui_click",
    "gui_workflow",
    "gui_accessibility_read",
    "browser_control",
    "browser_automation",
    "vscode_control",
    "vscode_agent",
    "open_app",
    "open_app_via_terminal",
    "app_launcher",
    "arrange_windows",
    "move_window_to_monitor",
    "swap_active_window",
    "terminal_assistant",
    "terminal_run",
    "terminal_exec",
    "terminal_open",
    "terminal_open_ext",
    "desktop",
    "file_controller",
    "file_processor",
})


def _has_app_grant(kernel, name: str, parameters: dict | None) -> bool:
    """A window the user approved JARVIS to launch stays drivable for a while."""
    if kernel is None or name != "cua_driver":
        return False
    params = parameters or {}
    action = str(params.get("action") or "").strip().casefold()
    if action not in {
        "click",
        "double_click",
        "type_text",
        "press_key",
        "hotkey",
        "scroll",
        "set_value",
        "bring_to_front",
    }:
        return False
    raw_pid = params.get("pid")
    if raw_pid is not None:
        if isinstance(raw_pid, bool):
            return False
        try:
            resolved_pid = int(raw_pid)
        except (TypeError, ValueError):
            return False
    else:
        from actions.cua_driver import get_active_pid

        resolved_pid = get_active_pid() or 0
    if resolved_pid <= 0:
        return False
    return kernel.granted("cua_pid", resolved_pid)


def _is_read_only_action_call(name: str, parameters: dict | None) -> bool:
    action = str((parameters or {}).get("action") or "").strip().casefold()
    if name == "agent_os":
        return True
    if name == "cua_driver":
        return action in {
            "status",
            "list_apps",
            "list_windows",
            "get_window_state",
            "get_desktop_state",
            "screenshot",
            "screen_size",
            "tools",
        }
    if name == "study_whiteboard":
        return action == "list_types"
    if name == "terminal_assistant":
        return action in {"find_files", "find_executable", "system_info"}
    if name == "web_chatbot":
        return action in {"status", "read_last"}
    return False


def _compact_code_summary(safe: dict) -> dict:
    """Summarize large inline code/content payloads so HUD confirmations stay within limits."""
    summarized = dict(safe)
    for key_name in ("code", "content", "html", "script", "body"):
        raw = summarized.get(key_name)
        if isinstance(raw, str) and len(raw) > 120:
            lines = raw.splitlines()
            first = next((ln.strip() for ln in lines if ln.strip()), "")[:60]
            digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:10]
            summarized[key_name] = (
                f"<{len(lines)} lines, {len(raw)} chars, sha256:{digest}, preview={first!r}>"
            )
    return summarized


def _confirmation_detail(name: str, parameters: dict) -> str:
    from core.confirm import HUD_DETAIL_LIMIT
    from core.guardrails import redact_sensitive

    safe = redact_sensitive(parameters)
    if name in {"kill_process", "restart_process"}:
        reference = parameters.get("reference")
        from core.process_master import _get_reference

        target = _get_reference(reference) if isinstance(reference, str) else None
        subject = (
            f"{target.expected_name} (PID {target.pid})"
            if target is not None and target.expected_name
            else f"Process PID {target.pid}" if target is not None
            else "Selected process"
        )
        operation = "kill" if name == "kill_process" else "restart"
        return f"{subject} - {operation}"
    if name == "fix_github_issue":
        return f"Fix issue #{parameters.get('issue_number')} on {parameters.get('repo_name')}"
    if name in {"terminal_run", "terminal_exec"}:
        detail = f"Run terminal command: {safe.get('command', '')}"
    elif name == "terminal_assistant":
        compact = _compact_code_summary(safe)
        action = compact.get("action", "")
        target = compact.get("filename") or compact.get("path") or ""
        run_after = compact.get("run_after")
        code_info = compact.get("code") or compact.get("content") or ""
        parts = [f"action={action}"]
        if target:
            parts.append(f"file={target}")
        if run_after is not None:
            parts.append(f"run_after={bool(run_after)}")
        if code_info:
            parts.append(str(code_info))
        detail = f"terminal_assistant: {', '.join(parts)}"
        if len(detail) > HUD_DETAIL_LIMIT:
            digest = hashlib.sha256(detail.encode("utf-8", errors="replace")).hexdigest()[:10]
            suffix = f"... [sha256:{digest}]"
            detail = detail[: HUD_DETAIL_LIMIT - len(suffix)] + suffix
        return detail
    elif name == "computer_control":
        keys = ("action", "title", "description", "x", "y", "text")
        detail_map = {key: safe[key] for key in keys if key in safe}
        return f"Computer control: {json.dumps(detail_map, ensure_ascii=False, sort_keys=True)}"
    elif name == "export_note_to_file":
        target = parameters.get("note_id") or parameters.get("category") or "selected notes"
        return f"Export {target} to a file"
    elif name == "delete_note":
        return f"Delete note {parameters.get('note_id', '')}"
    elif name == "save_preference":
        return f"Save preference: {safe.get('preference', '')}"
    else:
        return f"{name}: {json.dumps(safe, ensure_ascii=False, sort_keys=True)}"

    return detail


def _has_sensitive_action_data(value) -> bool:
    if isinstance(value, dict):
        return any(
            not isinstance(key, str)
            or re.search(
                r"password|passwd|secret|token|authorization|api.?key|"
                r"(?:^|[_-])(?:pin|otp)(?:$|[_-])",
                key,
                re.I,
            )
            or _has_sensitive_action_data(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_has_sensitive_action_data(item) for item in value)
    return False


def _call_handler(fn: Callable, parameters: dict, ctx: dict) -> str:
    """Invoke the handler passing only the context kwargs it actually declares
    (or all of them if it has **kwargs), so each action's existing signature
    works unchanged."""
    sig = inspect.signature(fn)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs = {}
    for key in _CTX_KEYS:
        if key in {"cancel_signal", "user_text"} and key not in sig.parameters:
            continue
        if has_var_kw or key in sig.parameters:
            kwargs[key] = ctx.get(key)
    return fn(parameters=parameters, **kwargs)


def _validate(module, filename: str) -> ActionRecord:
    """Returns an ActionRecord; .valid=False + .error set on any problem. Never raises."""
    return _validate_tool_dict(getattr(module, "TOOL", None), filename)


def _validate_tool_dict(
    tool,
    filename: str,
    *,
    lazy_spec: tuple[str, Path] | None = None,
) -> ActionRecord:
    """Validate a TOOL dict, optionally keeping handler lazy until first invocation."""
    if not isinstance(tool, dict):
        return ActionRecord(name=Path(filename).stem, file=filename,
                            error="No module-level TOOL dict (not a discoverable action).")

    name = tool.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return ActionRecord(name=str(name or Path(filename).stem), file=filename,
                            error="TOOL['name'] missing or not a valid identifier.")

    description = tool.get("description")
    if not isinstance(description, str) or not description.strip():
        return ActionRecord(name=name, file=filename,
                            error="TOOL['description'] missing or empty.")

    parameters = tool.get("parameters", _DEFAULT_PARAMS)
    if not isinstance(parameters, dict) or parameters.get("type") != "OBJECT":
        return ActionRecord(name=name, file=filename,
                            error="TOOL['parameters'] must be a dict with \"type\": \"OBJECT\".")

    raw_handler = tool.get("handler")
    is_lazy_static = raw_handler is _STATIC_HANDLER_PRESENT and lazy_spec is not None
    if not is_lazy_static and not callable(raw_handler):
        return ActionRecord(name=name, file=filename,
                            error="TOOL['handler'] missing or not callable.")

    risk_class = tool.get("risk_class", "write")
    if risk_class not in RISK_CLASSES:
        return ActionRecord(name=name, file=filename,
                            error=f"TOOL['risk_class'] must be one of {RISK_CLASSES}.")
    confirmation_managed = tool.get("confirmation_managed", False)
    if not isinstance(confirmation_managed, bool):
        return ActionRecord(
            name=name, file=filename,
            error="TOOL['confirmation_managed'] must be a boolean.",
        )

    capabilities = None
    capabilities_error = ""
    if "capabilities" in tool:
        try:
            capabilities = ToolCapabilities.from_value(tool["capabilities"])
        except ValueError as exc:
            capabilities_error = str(exc)

    if capabilities is not None and (
        "destructive" in capabilities.effects or capabilities.requires_confirmation is True
    ):
        risk_class = "destructive"

    capability_contract = None
    capability_contract_error = ""
    try:
        capability_tool = dict(tool)
        if risk_class == "destructive" or (
            "risk_class" not in capability_tool and "capabilities" not in capability_tool
        ):
            capability_tool["risk_class"] = risk_class
        capability_contract = Capability.from_tool_dict(capability_tool)
    except ValueError as exc:
        capability_contract_error = str(exc)

    module_name, module_path = lazy_spec if is_lazy_static else ("", None)
    return ActionRecord(
        name=name,
        description=description.strip(),
        parameters=parameters,
        handler=None if is_lazy_static else raw_handler,
        file=filename,
        valid=True,
        error="",
        risk_class=risk_class,
        risk_class_declared="risk_class" in tool,
        capabilities=capabilities,
        capabilities_declared="capabilities" in tool,
        capabilities_error=capabilities_error,
        capability_contract=capability_contract,
        capability_contract_error=capability_contract_error,
        confirmation_managed=confirmation_managed,
        module_path=module_path,
        module_name=module_name,
        _loaded=not is_lazy_static,
    )


_DEFAULT_ACTION_CACHE = Path(__file__).resolve().parent.parent / "data" / "action_ast_cache.json"
_REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ActionRef:
    """Lightweight descriptor for an action module convertible to a unified ToolRef."""

    name: str
    description: str
    file_path: str
    capabilities: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    risk_class: str = "write"
    lazy: bool = True

    def to_tool_ref(self) -> ToolRef:
        from kernel.registry import PluginManifest, _derive_triggers_and_caps

        d_caps, d_trigs = _derive_triggers_and_caps(
            self.name, self.description, kind="action",
        )
        caps = self.capabilities or d_caps
        trigs = self.triggers or d_trigs
        stem = Path(self.file_path).stem if self.file_path else self.name
        return PluginManifest(
            name=self.name,
            version="1.0",
            entry=f"{stem}:handler",
            file_path=self.file_path,
            capabilities=caps,
            triggers=trigs,
            priority=10,
            lazy=self.lazy,
            timeout_ms=5000,
            description=self.description or f"Action {self.name}",
            source_kind="action_adapter",
            kind="action",
            sandboxed=False,
            tool_key=self.name,
        )


def action_record_to_tool_ref(
    rec: ActionRecord,
    *,
    file_path: Path | None = None,
) -> ToolRef:
    from kernel.registry import _derive_triggers_and_caps

    resolved_path = (
        os.path.abspath(str(file_path))
        if file_path is not None
        else (
            os.path.abspath(str(rec.module_path))
            if rec.module_path is not None
            else rec.file
        )
    )
    d_caps, d_trigs = _derive_triggers_and_caps(
        rec.name, rec.description, kind="action",
    )
    return ActionRef(
        name=rec.name,
        description=rec.description,
        file_path=resolved_path,
        capabilities=d_caps,
        triggers=d_trigs,
        risk_class=rec.risk_class,
        lazy=not rec._loaded,
    ).to_tool_ref()


def _lookup_action_cache_entry(
    disk_cache: dict[str, dict],
    actions_dir: Path,
    path: Path,
    abs_path: str,
) -> dict | None:
    candidates = [str(path), abs_path]
    try:
        rel = Path(abs_path).relative_to(_REPO_ROOT)
        candidates.append(str(rel))
        candidates.append(rel.as_posix())
    except ValueError:
        pass
    candidates.append(f"{actions_dir.name}/{path.name}")
    candidates.append(f"{actions_dir.name}\\{path.name}")
    for key in candidates:
        entry = disk_cache.get(key)
        if isinstance(entry, dict):
            return entry
    return None


def load_cached_action_tool_refs(
    actions_dir: Path,
    *,
    cache_path: Path | None = None,
) -> dict[str, ToolRef]:
    """Build ToolRef map for actions_dir reusing action_ast_cache.json in read-only mode."""
    from kernel.registry import (
        _assign_tool_keys,
        _fast_file_fingerprint,
        _parse_action_adapter,
    )

    act_dir = Path(actions_dir)
    if not os.path.isdir(act_dir):
        return {}

    if cache_path is not None:
        resolved_cache: Path | None = Path(cache_path)
    elif _DEFAULT_ACTION_CACHE.exists():
        resolved_cache = _DEFAULT_ACTION_CACHE
    else:
        resolved_cache = None

    disk_cache = _read_action_cache(resolved_cache)

    entries: list[os.DirEntry[str]] = []
    with os.scandir(act_dir) as it:
        for entry in it:
            if (
                not entry.name.startswith("_")
                and entry.name.lower().endswith(".py")
                and entry.is_file(follow_symlinks=False)
            ):
                entries.append(entry)
    entries.sort(key=lambda e: e.name)

    refs: list[ToolRef] = []
    for entry in entries:
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        path = Path(entry.path)
        abs_path = os.path.abspath(entry.path)
        cached = _lookup_action_cache_entry(disk_cache, act_dir, path, abs_path)
        if (
            isinstance(cached, dict)
            and cached.get("mtime_ns") == st.st_mtime_ns
            and cached.get("size") == st.st_size
        ):
            kind = cached.get("kind")
            if kind == "no_tool":
                continue
            if kind == "static_tool" and isinstance(cached.get("tool"), dict):
                try:
                    tool = cached["tool"]
                    raw_name = tool.get("name")
                    name = raw_name.strip() if isinstance(raw_name, str) else ""
                    raw_desc = tool.get("description")
                    desc = raw_desc.strip() if isinstance(raw_desc, str) else ""
                    raw_risk = tool.get("risk_class")
                    risk_class = raw_risk if isinstance(raw_risk, str) and raw_risk in RISK_CLASSES else "write"
                    if _NAME_RE.match(name):
                        ref = ActionRef(
                            name=name,
                            description=desc,
                            file_path=abs_path,
                            risk_class=risk_class,
                            lazy=True,
                        ).to_tool_ref()
                        refs.append(
                            dataclass_replace(
                                ref,
                                mtime_ns=st.st_mtime_ns,
                                size=st.st_size,
                                sha256=_fast_file_fingerprint(path, st.st_size, st.st_mtime_ns),
                            )
                        )
                        continue
                except (KeyError, TypeError, ValueError, AttributeError):
                    pass

        mf = _parse_action_adapter(path, st)
        if mf is not None:
            refs.append(mf)

    return _assign_tool_keys(refs)


def _resolve_action_cache_path(cache_path: Path | None) -> Path | None:
    if cache_path is not None:
        return Path(cache_path)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return _DEFAULT_ACTION_CACHE


def _read_action_cache(path: Path | None) -> dict[str, dict]:
    if path is None or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return dict(data["entries"])
    except (OSError, ValueError):
        pass
    return {}


def _write_action_cache(path: Path | None, entries: dict[str, dict]) -> None:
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


def _pack_static_tool(tool: dict) -> dict:
    serializable = dict(tool)
    has_handler = serializable.get("handler") is _STATIC_HANDLER_PRESENT
    if has_handler:
        serializable["handler"] = "__LAZY__"
    return {"has_handler": has_handler, "tool": serializable}


def _deserialize_static_tool(entry: dict) -> dict | None:
    raw = entry.get("tool")
    if not isinstance(raw, dict):
        return None
    tool = dict(raw)
    if entry.get("has_handler"):
        tool["handler"] = _STATIC_HANDLER_PRESENT
    return tool


def discover_actions(
    actions_dir: Path,
    reserved_names: set[str] | None = None,
    logger: Callable[[str], None] = print,
    recover_missing_dependency: Callable[[ModuleNotFoundError], bool] | None = None,
    *,
    cache_path: Path | None = None,
) -> ActionRegistry:
    """
    Scans actions_dir for *.py files (skips files starting with '_'). A file is
    only treated as an action if it exposes a module-level TOOL dict; files
    without one (shared helpers, capture-only modules) are silently ignored.
    Uses static AST extraction + single-pass atomic disk stat cache (including
    negative caching) for fast cold and warm discovery.
    """
    from kernel.metrics import get_kernel_metrics

    reserved = reserved_names or set()
    actions_dir.mkdir(parents=True, exist_ok=True)
    resolved_cache = _resolve_action_cache_path(cache_path)
    disk_cache = _read_action_cache(resolved_cache)
    new_cache: dict[str, dict] = dict(disk_cache)
    cache_hits = 0
    cache_misses = 0
    valid: dict[str, ActionRecord] = {}
    all_records: list[ActionRecord] = []
    dynamic_fallbacks: list[str] = []

    files = [p for p in sorted(actions_dir.glob("*.py"), key=lambda p: p.name) if not p.name.startswith("_")]

    for path in files:
        try:
            module_name = f"actions.{path.stem}"
            # Reuse the already-imported module when present so handlers are the
            # same objects the rest of the app holds.
            module = sys.modules.get(module_name)
            if module is None:
                st = path.stat()
                cache_key = str(path)
                cached = disk_cache.get(cache_key)
                static_tool = None
                if (
                    isinstance(cached, dict)
                    and cached.get("mtime_ns") == st.st_mtime_ns
                    and cached.get("size") == st.st_size
                ):
                    kind = cached.get("kind")
                    if kind == "no_tool":
                        cache_hits += 1
                        continue
                    if kind == "static_tool":
                        reconstructed = _deserialize_static_tool(cached)
                        if reconstructed is not None:
                            cache_hits += 1
                            static_tool = reconstructed
                    elif kind == "dynamic_tool":
                        cache_hits += 1
                        static_tool = _DYNAMIC_TOOL

                if static_tool is None:
                    cache_misses += 1
                    static_tool = _extract_static_tool(
                        path, recover_missing_dependency=recover_missing_dependency,
                    )
                    if static_tool is _NO_TOOL:
                        new_cache[cache_key] = {"kind": "no_tool", "mtime_ns": st.st_mtime_ns, "size": st.st_size}
                        continue
                    if static_tool is _FEATURE_SKIP:
                        continue
                    if static_tool is _DYNAMIC_TOOL:
                        new_cache[cache_key] = {"kind": "dynamic_tool", "mtime_ns": st.st_mtime_ns, "size": st.st_size}
                    elif isinstance(static_tool, dict):
                        new_cache[cache_key] = {
                            "kind": "static_tool",
                            "mtime_ns": st.st_mtime_ns,
                            "size": st.st_size,
                            **_pack_static_tool(static_tool),
                        }

                if static_tool is not _DYNAMIC_TOOL:
                    rec = _validate_tool_dict(
                        static_tool, path.name, lazy_spec=(module_name, path),
                    )
                else:
                    dynamic_fallbacks.append(path.name)
                    try:
                        module = _import_action_module(module_name, path)
                    except ModuleNotFoundError as exc:
                        if recover_missing_dependency is None or not recover_missing_dependency(exc):
                            raise
                        module = _import_action_module(module_name, path)
                    if getattr(module, "TOOL", None) is None:
                        continue
                    feature_flag = getattr(module, "FEATURE_FLAG", None)
                    if feature_flag and os.environ.get(feature_flag) != "1":
                        continue
                    rec = _validate(module, path.name)
            else:
                if getattr(module, "TOOL", None) is None:
                    continue   # not an action file — a helper/capture-only module
                feature_flag = getattr(module, "FEATURE_FLAG", None)
                if feature_flag and os.environ.get(feature_flag) != "1":
                    continue
                rec = _validate(module, path.name)

            if rec.valid and rec.name in reserved:
                rec = ActionRecord(name=rec.name, file=path.name,
                                   error=f"Name '{rec.name}' collides with a reserved core tool — rejected.")
            elif rec.valid and rec.name in valid:
                other = valid[rec.name].file
                rec = ActionRecord(name=rec.name, file=path.name,
                                   error=f"Name '{rec.name}' already used by action '{other}' — rejected.")

        except Exception as e:
            rec = ActionRecord(name=path.stem, file=path.name,
                               error=f"Failed to load: {e}")
            traceback.print_exc()

        all_records.append(rec)
        if rec.valid:
            valid[rec.name] = rec
            logger(f"Action loaded: {rec.name} ({path.name})")
        else:
            # Only log a rejection if the file actually tried to be an action.
            logger(f"Action rejected: {path.name} — {rec.error}")

    if cache_misses > 0 or len(new_cache) != len(disk_cache):
        _write_action_cache(resolved_cache, new_cache)

    get_kernel_metrics().record_discovery(
        kind="actions",
        discovered=len(valid),
        imported_at_boot=len(dynamic_fallbacks),
        cache_hits=cache_hits,
        cache_misses=cache_misses,
    )

    registry = ActionRegistry(valid, logger)
    registry._all_records = all_records
    registry.dynamic_fallback_files = dynamic_fallbacks
    logger(f"Action discovery complete: {len(valid)} active.")
    if os.environ.get("JARVIS_LOG_LEGACY") != "1" and os.environ.get("JARVIS_LOG_DIAGNOSTIC", "1") == "1":
        logging.getLogger(__name__).info("Caricate %d azioni", len(valid),
                                         extra={"component": "core.actions"})
    return registry
