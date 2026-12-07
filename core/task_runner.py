"""TaskRunner: runs a planned sequence of tools on its own. No Qt imports.

Steps are {"tool", "args"} (optionally "fallback": another step, used when the tool fails).
`read` actions run back to back; `write` and `destructive` steps pause for confirmation.
An optional keyed approval can cover a bounded group of window-layout actions.
An optional keyed HUD gate makes the user's approval independent of the model.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from core.audit_log import AuditLog

MAX_STEPS = 12
_BATCH_WINDOW_ACTIONS = frozenset({
    "arrange_windows", "move_window_to_monitor", "restore_layout",
})
_RISK_ORDER = {"read": 0, "write": 1, "destructive": 2}
_LOG = logging.getLogger(__name__)
_AUDIT_PATH = Path(__file__).resolve().parent.parent / "config" / "audit.jsonl"
_AUDIT_SALT = secrets.token_bytes(32)


def _risk_rank(risk: str) -> int:
    return _RISK_ORDER.get(risk, 1)  # unknown classes are treated as write
_FAIL_PREFIXES = ("No ready-made", "Invalid request", "3D generation failed", "Action '", "Tool '")
_PART_WORDS = {"cpu": "cpu", "processore": "cpu", "ram": "ram", "memoria": "ram", "ventola": "fan",
               "fan": "fan", "scheda madre": "motherboard", "motherboard": "motherboard", "case": "case"}


class TaskRunner:
    def __init__(self, registry, ctx_factory: Callable[[], dict] | None = None, run_async: bool = True,
                 checkpoint_path: str | Path | None = None, *, require_hud_approval: bool = False,
                 audit_log: AuditLog | None = None,
                 context_provider: Callable[[], str | None] | None = None):
        self._registry = registry
        self._ctx = ctx_factory or (lambda: {})
        self._async = run_async
        self._require_hud_approval = require_hud_approval
        self._audit = audit_log or AuditLog(_AUDIT_PATH)
        if context_provider is None:
            from core.confirm import active_context_hash

            context_provider = active_context_hash
        self._context_provider = context_provider
        self._checkpoint = Path(checkpoint_path) if checkpoint_path else None
        self._lock = threading.RLock()
        self._reset()

    def _reset(self) -> None:
        self.objective = ""
        self.steps: list[dict] = []
        self.index = 0
        self.status = "idle"
        self._run_id: str | None = None
        self._thread: threading.Thread | None = None
        self._approved_details: str | None = None
        self._approved_context_hash: str | None = None
        self._approved_window_hash: str | None = None
        self._batch_confirmation = False
        self._approved_batch: dict[int, str] = {}
        self._batch_context_hash: str | None = None
        self._batch_window_hash: str | None = None

    def _save(self) -> None:
        """Atomically serialise the task so it can be inspected/resumed after a crash."""
        if self._checkpoint is None:
            return
        with self._lock:
            data = {"run_id": self._run_id, "objective": self.objective, "status": self.status,
                    "index": self.index, "steps": self.steps}
            if self._require_hud_approval:
                data = {
                    "run_id": self._run_id, "status": self.status, "index": self.index,
                    "steps": [{"tool": s["tool"], "risk": s["risk"], "state": s["state"]}
                              for s in self.steps],
                    "details_redacted": True,
                }
            try:
                self._checkpoint.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._checkpoint.with_name(self._checkpoint.name + ".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
                os.replace(tmp, self._checkpoint)
            except OSError as exc:
                if self._require_hud_approval:
                    _LOG.error("TaskRunner checkpoint write failed (%s)", type(exc).__name__)

    # ---- public API -------------------------------------------------
    def start(self, objective: str, steps=None, *, batch_confirmation: bool = False) -> str:
        with self._lock:
            if self.status in ("running", "awaiting_confirmation"):
                return "A task is already active. Use task_runner_status, or task_runner_cancel first."
            if not isinstance(batch_confirmation, bool):
                return "Invalid plan: batch_confirmation must be a boolean."
            if batch_confirmation and not self._require_hud_approval:
                return "Invalid plan: batch confirmation requires keyed HUD approval."
            plan = steps if steps else plan_for(objective)
            try:
                plan = self._normalise(plan)
            except ValueError as exc:
                return f"Invalid plan: {exc}"
            if not plan:
                return ("I could not plan this objective automatically. Pass 'steps' "
                        "(a list of {tool, args}) or run the tools one by one.")
            self._reset()
            self.objective, self.steps, self.status = objective, plan, "running"
            self._batch_confirmation = batch_confirmation
            self._run_id = uuid.uuid4().hex
            run_id = self._run_id
            self._save()
        self._go(run_id)
        return self.status_text()

    def run_direct(self, tool: str, args: dict) -> str | None:
        """Track a single explicit write, using the configured approval policy."""
        if self._require_hud_approval:
            if not self._registry.has(tool) or self._registry.risk_class(tool) != "write":
                raise ValueError("direct task tracking only accepts write actions")
            return self.start(f"Direct action: {tool}", [{"tool": tool, "args": args}])
        with self._lock:
            if self.status in ("running", "awaiting_confirmation"):
                return None
            plan = self._normalise([{"tool": tool, "args": args}])
            if plan[0]["risk"] != "write":
                raise ValueError("direct task tracking only accepts write actions")
            self._reset()
            self.objective = f"Direct action: {tool}"
            self.steps = plan
            self.steps[0]["confirmed"] = True
            self.status = "running"
            self._run_id = uuid.uuid4().hex
            run_id = self._run_id
            self._save()

        self._loop(run_id)
        with self._lock:
            return self.steps[0]["result"]

    def confirm(self) -> str:
        if self._require_hud_approval:
            return self._request_hud_approval()
        with self._lock:
            if self.status != "awaiting_confirmation":
                return "No step is waiting for confirmation."
            self.steps[self.index]["confirmed"] = True
            self.status = "running"
            run_id = self._run_id
            self._save()
        self._go(run_id)
        return self.status_text()

    def _request_hud_approval(self) -> str:
        from core import confirm

        context_at_request = self._context_provider()
        with self._lock:
            if self.status != "awaiting_confirmation":
                return "No step is waiting for confirmation."
            run_id, index = self._run_id, self.index
            if run_id is None:
                return "Task identity is unavailable; no action was executed."
            step = self.steps[index]
            action = step["tool"]
            title = f"Approve task step: {action}"
            rejection_reason = None
            try:
                batch = self._approval_batch(index)
                if len(batch) > 1:
                    approved = json.dumps(
                        {"steps": [json.loads(detail) for detail in batch.values()]},
                        ensure_ascii=False, sort_keys=True,
                    )
                    title = "Approve window layout steps"
                else:
                    approved = self._approval_details(step)
            except ValueError as exc:
                batch = {}
                approved = ""
                rejection_reason = str(exc)
            context_hash = hashlib.sha256(
                _AUDIT_SALT
                + (approved or action).encode("utf-8")
                + (context_at_request or "unavailable").encode("utf-8")
            ).hexdigest()

        try:
            self._audit.record_confirmation(
                task_id=run_id, step_id=str(index), action=action,
                decision="request", context_hash=context_hash,
            )
        except (OSError, ValueError) as exc:
            _LOG.error("[F1] Confirmation audit failed: %s", type(exc).__name__)
            return "Confirmation audit is unavailable; action refused."

        if rejection_reason is not None:
            self._audit.record_confirmation(
                task_id=run_id, step_id=str(index), action=action,
                decision="rejected", context_hash=context_hash,
            )
            return f"Cannot request confirmation: {rejection_reason}."

        if context_at_request is None:
            self._audit.record_confirmation(
                task_id=run_id, step_id=str(index), action=action,
                decision="unavailable", context_hash=context_hash,
            )
            return "Active window context is unavailable; action refused."

        def audit_decision(decision: str) -> None:
            self._audit.record_confirmation(
                task_id=run_id, step_id=str(index), action=action,
                decision=decision, context_hash=context_hash,
            )
            _LOG.info("[F1] Confirmation %s for %s", decision, action)

        def approve() -> str:
            if self._context_provider() != context_at_request:
                self._audit.record_confirmation(
                    task_id=run_id, step_id=str(index), action=action,
                    decision="context_changed", context_hash=context_hash,
                )
                with self._lock:
                    if (self._run_id == run_id and self.status == "awaiting_confirmation"
                            and self.index == index):
                        self.steps[index]["state"] = "cancelled"
                        self.status = "cancelled"
                        self._save()
                return "Active window changed after approval; task cancelled."
            with self._lock:
                if (self._run_id != run_id or self.status != "awaiting_confirmation"
                        or self.index != index):
                    return "Task changed; no action was executed."
                if any(i >= len(self.steps) for i in batch):
                    return "Task changed; no action was executed."
                try:
                    current_batch = {
                        i: self._approval_details(self.steps[i]) for i in batch
                    }
                except ValueError:
                    return "Task changed; no action was executed."
                if current_batch != batch:
                    return "Task changed; no action was executed."
                self.steps[index]["confirmed"] = True
                self._approved_details = batch[index]
                self._approved_context_hash = context_hash
                self._approved_window_hash = context_at_request
                if len(batch) > 1:
                    self._approved_batch = batch
                    self._batch_context_hash = context_hash
                    self._batch_window_hash = context_at_request
                self.status = "running"
                self._save()
            self._go(run_id)
            return self.status_text()

        def reject() -> None:
            with self._lock:
                if (self._run_id == run_id and self.status == "awaiting_confirmation"
                        and self.index == index):
                    self.cancel()

        response = confirm.request_keyed(
            hashlib.sha256(
                _AUDIT_SALT + run_id.encode("ascii") + str(index).encode("ascii")
                + approved.encode("utf-8")
            ).hexdigest(),
            title,
            approved,
            approve,
            on_cancel=reject, on_decision=audit_decision,
        )
        if "[CONFIRMATION_PENDING]" not in response:
            decision = "rejected" if "limit" in response.lower() else "unavailable"
            self._audit.record_confirmation(
                task_id=run_id, step_id=str(index), action=action,
                decision=decision, context_hash=context_hash,
            )
        return response

    def _approval_batch(self, index: int) -> dict[int, str]:
        from core.confirm import HUD_DETAIL_LIMIT

        step = self.steps[index]
        details = self._approval_details(step)
        batch = {index: details}
        if not self._batch_confirmation or step["risk"] != "write" or step["tool"] not in _BATCH_WINDOW_ACTIONS:
            return batch
        for i in range(index + 1, len(self.steps)):
            following = self.steps[i]
            if following["risk"] != "write" or following["tool"] not in _BATCH_WINDOW_ACTIONS:
                break
            detail = self._approval_details(following)
            candidate = [json.loads(item) for item in (*batch.values(), detail)]
            if len(json.dumps({"steps": candidate}, ensure_ascii=False, sort_keys=True)) > HUD_DETAIL_LIMIT:
                break
            batch[i] = detail
        return batch

    def cancel(self) -> str:
        with self._lock:
            if self.status not in ("running", "awaiting_confirmation"):
                return "No active task to cancel."
            self._run_id = None  # invalidates any thread still working on this run
            self._approved_batch.clear()
            self.status = "cancelled"
            for step in self.steps[self.index:]:
                if step["state"] in ("pending", "awaiting_confirmation"):
                    step["state"] = "cancelled"
            self._save()
        return "Task cancelled."

    def wait(self, timeout: float = 30.0) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def status_text(self) -> str:
        with self._lock:
            if self.status == "idle":
                return "No task has been started."
            lines = [f"Task '{self.objective}': {self.status}"]
            for i, step in enumerate(self.steps, 1):
                detail = f" -> {step['result'][:160]}" if step.get("result") else ""
                lines.append(f"{i}. {step['tool']} [{step['state']}]{detail}")
            if self.status == "awaiting_confirmation":
                step = self.steps[self.index]
                if self._require_hud_approval:
                    lines.append(
                        f"Call task_runner_confirm to show the keyed HUD approval for "
                        f"{step['tool']} ({step['risk']}); the user must approve it on the HUD."
                    )
                else:
                    lines.append(
                        f"Waiting for the user's OK before running {step['tool']} ({step['risk']}). "
                        "Ask them, then call task_runner_confirm (or task_runner_cancel)."
                    )
            return "\n".join(lines)

    def snapshot(self) -> dict[str, int | str]:
        """Return a small, lock-protected status summary for the HUD."""
        with self._lock:
            total = len(self.steps)
            completed = sum(step["state"] == "done" for step in self.steps)
            progress = 100 if self.status == "done" else (
                round(completed * 100 / total) if total else 0
            )
            return {
                "status": self.status,
                "completed": completed,
                "total": total,
                "progress": progress,
            }

    # ---- internals --------------------------------------------------
    def _normalise(self, plan) -> list[dict]:
        if not isinstance(plan, list) or len(plan) > MAX_STEPS:
            raise ValueError(f"steps must be a list of at most {MAX_STEPS} items")
        out = []
        for raw in plan:
            step = self._one(raw)
            if self._require_hud_approval and isinstance(raw, dict) and "fallback" in raw:
                raise ValueError("fallback is not supported with HUD approval")
            if isinstance(raw, dict) and isinstance(raw.get("fallback"), dict):
                step["fallback"] = self._one(raw["fallback"])
                # the fallback can run without a second prompt, so gate on the worst case
                step["risk"] = max(step["risk"], step["fallback"]["risk"], key=_risk_rank)
            out.append(step)
        return out

    def _one(self, raw) -> dict:
        tool = raw.get("tool") if isinstance(raw, dict) else None
        if (not tool or not self._registry.has(tool) or tool.startswith("task_runner")
                or tool == "fix_github_issue"):
            raise ValueError(f"unknown or not allowed tool: {tool!r}")
        args = raw.get("args") or {}
        if not isinstance(args, dict):
            raise ValueError("args must be an object")
        step = {"tool": tool, "args": dict(args), "risk": self._registry.risk_class(tool),
                "state": "pending", "result": "", "confirmed": False}
        if self._require_hud_approval:
            details = self._approval_details(step)
            step["args"] = json.loads(details)["args"]
        return step

    def _approval_details(self, step: dict) -> str:
        from core.confirm import HUD_DETAIL_LIMIT
        from core.guardrails import redact_sensitive

        def has_sensitive_key(value) -> bool:
            if isinstance(value, dict):
                return any(
                    not isinstance(key, str)
                    or re.search(
                        r"password|passwd|secret|token|authorization|api.?key|"
                        r"(?:^|[_-])(?:pin|otp)(?:$|[_-])",
                        key, re.I,
                    )
                    or has_sensitive_key(item)
                    for key, item in value.items()
                )
            if isinstance(value, list):
                return any(has_sensitive_key(item) for item in value)
            return False

        if self._registry.risk_class(step["tool"]) != step["risk"]:
            raise ValueError("tool risk changed")
        try:
            payload = {"tool": step["tool"], "risk": step["risk"], "args": step["args"]}
            details = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
            normalized = json.loads(details)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("approval arguments must be JSON values") from exc
        if normalized["args"] != step["args"]:
            raise ValueError("approval arguments must use JSON-compatible values")
        if len(details) > HUD_DETAIL_LIMIT:
            raise ValueError("approval details exceed the HUD limit")
        if has_sensitive_key(normalized["args"]) or redact_sensitive(normalized) != normalized:
            raise ValueError("sensitive values are not supported in HUD approval")
        return details

    def _go(self, run_id: str) -> None:
        if self._async:
            self._thread = threading.Thread(target=self._loop, args=(run_id,), name="task-runner", daemon=True)
            self._thread.start()
        else:
            self._loop(run_id)

    def _loop(self, run_id: str) -> None:
        while True:
            with self._lock:
                if self._run_id != run_id or self.status != "running":
                    return
                if self.index >= len(self.steps):
                    self.status = "done"
                    self._save()
                    return
                step = self.steps[self.index]
                candidate = None
                if self._require_hud_approval:
                    try:
                        details = self._approval_details(step)
                    except ValueError as exc:
                        step["state"], step["result"], self.status = "failed", str(exc), "failed"
                        self._save()
                        return
                    if self.index in self._approved_batch:
                        if details != self._approved_batch[self.index]:
                            step["state"], step["result"], self.status = "failed", "Approved step changed.", "failed"
                            self._approved_batch.clear()
                            self._save()
                            return
                        step["confirmed"] = True
                        self._approved_details = details
                        self._approved_context_hash = self._batch_context_hash
                        self._approved_window_hash = self._batch_window_hash
                    if step["confirmed"] and details != self._approved_details:
                        step["state"], step["result"], self.status = "failed", "Approved step changed.", "failed"
                        self._save()
                        return
                    candidate = json.loads(details)
                if step["risk"] != "read" and not step["confirmed"]:
                    step["state"] = "awaiting_confirmation"
                    self.status = "awaiting_confirmation"
                    self._save()
                    return
                step["state"] = "running"
                self._save()
            try:
                self._run_step(step, run_id, candidate)
            except (OSError, ValueError) as exc:
                _LOG.exception("Task step could not be recorded or executed")
                step["state"] = "failed"
                step["result"] = (
                    f"Task step failed ({type(exc).__name__}); "
                    "check whether the action ran before retrying."
                )
            with self._lock:
                if self._run_id != run_id:
                    return
                if step["state"] == "failed":
                    self._approved_batch.clear()
                    self.status = "failed"
                    self._save()
                    return
                self._approved_batch.pop(self.index, None)
                self.index += 1
                self._approved_details = None
                self._approved_context_hash = None
                self._approved_window_hash = None
                self._save()

    def _run_step(self, step: dict, run_id: str, approved_candidate: dict | None = None) -> None:
        for candidate in ((approved_candidate, None) if approved_candidate is not None
                          else (step, step.get("fallback"))):
            if not candidate:
                continue
            with self._lock:
                if self._run_id != run_id:
                    return
            args = dict(candidate["args"])
            is_approved_write = (
                self._require_hud_approval and candidate["risk"] in {"write", "destructive"}
            )
            if candidate["risk"] == "destructive":
                args["confirmed"] = True
            if is_approved_write:
                if self._context_provider() != self._approved_window_hash:
                    self._audit.record_confirmation(
                        task_id=run_id, step_id=str(self.index), action=candidate["tool"],
                        decision="context_changed",
                        context_hash=self._approved_context_hash or "",
                    )
                    step["result"] = "Active window changed after approval."
                    step["state"] = "failed"
                    return
                self._audit.record_confirmation(
                    task_id=run_id, step_id=str(self.index), action=candidate["tool"],
                    decision="execution_started",
                    context_hash=self._approved_context_hash or "",
                )
            try:
                if is_approved_write:
                    outcome = self._registry.run_after_approval(
                        candidate["tool"], args, self._ctx(),
                    )
                else:
                    outcome = self._registry.run(candidate["tool"], args, self._ctx())
            except Exception as exc:
                failed = True
                result = f"Tool '{candidate['tool']}' failed: {exc}"
            else:
                result = str(outcome)
                failed = (
                    (isinstance(outcome, dict) and outcome.get("ok") is False)
                    or result.startswith(_FAIL_PREFIXES)
                )
            if is_approved_write:
                self._audit.record_confirmation(
                    task_id=run_id, step_id=str(self.index), action=candidate["tool"],
                    decision="execution_failed" if failed else "executed",
                    context_hash=self._approved_context_hash or "",
                )
            step["result"] = result
            if not failed:
                step["state"] = "done"
                return
        step["state"] = "failed"


_RUNNER: TaskRunner | None = None


def configure(registry, ctx_factory: Callable[[], dict] | None = None) -> TaskRunner:
    """Called by main.py once the action registry exists."""
    global _RUNNER
    _RUNNER = TaskRunner(registry, ctx_factory,
                         require_hud_approval=os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1",
                         checkpoint_path=Path(__file__).resolve().parent.parent / "config" / "task_checkpoint.json")
    return _RUNNER


def get_runner() -> TaskRunner | None:
    return _RUNNER


def plan_for(objective: str) -> list[dict]:
    """Deterministic plans for the known multi-step requests; [] when unsure."""
    text = str(objective or "").lower()
    plan: list[dict] = []
    wants_pc = re.search(r"\b(pc|computer)\b", text) is not None
    if wants_pc and re.search(r"smonta|esplod|disassembl|explode|spiega|explain", text):
        plan += [{"tool": "viewer_3d", "args": {"mode": "load_model", "model": "cad/pc.glb"}},
                 {"tool": "viewer_3d", "args": {"mode": "explode_model"}}]
        for word, part in _PART_WORDS.items():
            if re.search(rf"\b{re.escape(word)}\b", text):
                plan.append({"tool": "viewer_3d", "args": {"mode": "highlight_part", "part": part}})
                break
        return plan
    found = re.search(r"cerca(?:re)?\s+(?:una?\s+|un'|il\s+|la\s+)?(.+?)(?:\s+(?:su\s+google|online|sul web))?\s*(?:,|\be\b|\bpoi\b|$)", text)
    if found and re.search(r"\b3d\b|ologramm|hologram", text):
        query = found.group(1).strip()
        plan = [{"tool": "search_3d_model", "args": {"query": query},
                 "fallback": {"tool": "generate_3d_model", "args": {"prompt": query}}}]
        style = next((s for s in ("realistic", "blueprint", "toon", "flat", "hologram") if s in text), None)
        if style:
            plan.append({"tool": "viewer_3d", "args": {"mode": "set_material_style", "style": style}})
        return plan
    return []
