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

import copy
import hashlib
import importlib.util
import inspect
import json
import logging
import os
import re
import sys
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.harness.capabilities import Capability, ToolCapabilities

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}
_CTX_KEYS = (
    "player",
    "speak",
    "show_private_local",
    "focus_mode_controller",
    "response",
    "session_memory",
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


@dataclass
class ActionRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    handler: Callable | None = None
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

    # -- called by main.py from _execute_tool --
    def run(self, name: str, parameters: dict, ctx: dict | None = None) -> str:
        rec = self._actions.get(name)
        if rec is None or not rec.valid:
            return f"Action '{name}' is not available."
        context = ctx or {}
        if (
            os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1"
            and rec.risk_class in {"write", "destructive"}
            and not rec.confirmation_managed
        ):
            return self._request_hud_approval(
                name, rec.handler, rec.risk_class, parameters, context,
            )
        if rec.risk_class == "destructive" and parameters.get(CONFIRM_PARAM) is not True:
            return (f"Action '{name}' is destructive. Ask the user for explicit "
                    f"confirmation, then call it again with {CONFIRM_PARAM}=true.")
        return self._invoke(name, rec.handler, parameters, context)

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


def _confirmation_detail(name: str, parameters: dict) -> str:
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
        return f"Run terminal command: {safe.get('command', '')}"
    if name == "computer_control":
        keys = ("action", "title", "description", "x", "y", "text")
        detail = {key: safe[key] for key in keys if key in safe}
        return f"Computer control: {json.dumps(detail, ensure_ascii=False, sort_keys=True)}"
    if name == "export_note_to_file":
        target = parameters.get("note_id") or parameters.get("category") or "selected notes"
        return f"Export {target} to a file"
    if name == "delete_note":
        return f"Delete note {parameters.get('note_id', '')}"
    if name == "save_preference":
        return f"Save preference: {safe.get('preference', '')}"
    return f"{name}: {json.dumps(safe, ensure_ascii=False, sort_keys=True)}"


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
        if key == "cancel_signal" and key not in sig.parameters:
            continue
        if has_var_kw or key in sig.parameters:
            kwargs[key] = ctx.get(key)
    return fn(parameters=parameters, **kwargs)


def _validate(module, filename: str) -> ActionRecord:
    """Returns an ActionRecord; .valid=False + .error set on any problem. Never raises."""
    tool = getattr(module, "TOOL", None)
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

    handler = tool.get("handler")
    if not callable(handler):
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

    return ActionRecord(name=name, description=description.strip(), parameters=parameters,
                        handler=handler, file=filename, valid=True, error="",
                        risk_class=risk_class,
                        risk_class_declared="risk_class" in tool,
                        capabilities=capabilities,
                        capabilities_declared="capabilities" in tool,
                        capabilities_error=capabilities_error,
                        capability_contract=capability_contract,
                        capability_contract_error=capability_contract_error,
                        confirmation_managed=confirmation_managed,
                        behavior=_opt_upper(tool.get("behavior"), _BEHAVIORS),
                        scheduling=_opt_upper(tool.get("scheduling"), _SCHEDULING))


def discover_actions(
    actions_dir: Path,
    reserved_names: set[str] | None = None,
    logger: Callable[[str], None] = print,
    recover_missing_dependency: Callable[[ModuleNotFoundError], bool] | None = None,
) -> ActionRegistry:
    """
    Scans actions_dir for *.py files (skips files starting with '_'). A file is
    only treated as an action if it exposes a module-level TOOL dict; files
    without one (shared helpers, capture-only modules) are silently ignored.
    Import/validation errors and name collisions are logged and the file is
    skipped — they NEVER raise out of this function.
    """
    reserved = reserved_names or set()
    actions_dir.mkdir(parents=True, exist_ok=True)
    valid: dict[str, ActionRecord] = {}
    all_records: list[ActionRecord] = []

    files = sorted(actions_dir.glob("*.py"), key=lambda p: p.name)  # deterministic order
    for path in files:
        if path.name.startswith("_"):
            continue
        try:
            module_name = f"actions.{path.stem}"
            # Reuse the already-imported module when present so handlers are the
            # same objects the rest of the app holds.
            module = sys.modules.get(module_name)
            if module is None:
                def import_action_module(
                    module_name: str = module_name,
                    path: Path = path,
                ):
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

                try:
                    module = import_action_module()
                except ModuleNotFoundError as exc:
                    if recover_missing_dependency is None or not recover_missing_dependency(exc):
                        raise
                    module = import_action_module()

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

    registry = ActionRegistry(valid, logger)
    registry._all_records = all_records
    logger(f"Action discovery complete: {len(valid)} active.")
    if os.environ.get("JARVIS_LOG_LEGACY") != "1" and os.environ.get("JARVIS_LOG_DIAGNOSTIC", "1") == "1":
        logging.getLogger(__name__).info("Caricate %d azioni", len(valid),
                                         extra={"component": "core.actions"})
    return registry
