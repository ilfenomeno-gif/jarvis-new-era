"""Agent OS control surface: task memory, policy inspection and dry-run checks.

Policy is intentionally read-only here; edit data/agent_os_policy.json outside the agent.
"""

from __future__ import annotations

import json
from typing import Any

from core.agent_os import get_agent_os

_ACTIONS = ["status", "policy", "check", "task_begin", "task_status", "task_list",
            "task_resume", "task_finish"]


def agent_os(parameters: dict[str, Any] | None = None, **_context: Any) -> str:
    p = parameters or {}
    action = str(p.get("action", "")).strip().casefold()
    if action not in _ACTIONS:
        return json.dumps({"ok": False, "error": f"Unsupported action {action!r}; use {_ACTIONS}."})
    kernel = get_agent_os()
    try:
        if action == "status":
            return json.dumps({"ok": True, **kernel.status()}, ensure_ascii=False)
        if action == "policy":
            return json.dumps({"ok": True, "policy": kernel.policy}, ensure_ascii=False)
        if action == "check":
            args = json.loads(p.get("args_json") or "{}")
            decision = kernel.mediate(str(p.get("tool") or ""), args)
            return json.dumps({"ok": True, "allowed": decision.allowed, "reason": decision.reason})
        if action == "task_begin":
            return json.dumps({"ok": True, "task": kernel.begin_task(str(p.get("goal") or ""))}, ensure_ascii=False)
        if action == "task_list":
            return json.dumps({"ok": True, "tasks": kernel.list_tasks()}, ensure_ascii=False)
        task_id = p.get("task_id") or kernel.active_task
        if action == "task_status":
            if task_id is None:
                return json.dumps({"ok": False, "error": "no active task"})
            return json.dumps({"ok": True, "task": kernel.get_task(int(task_id))}, ensure_ascii=False)
        if action == "task_resume":
            return json.dumps({"ok": True, "task": kernel.resume_task(int(task_id))}, ensure_ascii=False)
        task = kernel.finish_task(
            int(task_id) if task_id else None, str(p.get("status") or "done"), str(p.get("notes") or ""),
        )
        return json.dumps({"ok": True, "task": task}, ensure_ascii=False)
    except (ValueError, TypeError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})


TOOL = {
    "name": "agent_os",
    "description": (
        "Agent OS kernel: persistent task memory and governance. task_begin(goal) opens a task whose "
        "tool calls are logged automatically; task_status/task_list/task_resume recover work across "
        "sessions; task_finish(status=done|failed|paused). status/policy show the active guardrails; "
        "check(tool,args_json) dry-runs a call against policy."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": _ACTIONS},
            "goal": {"type": "STRING"},
            "task_id": {"type": "INTEGER"},
            "status": {"type": "STRING", "enum": ["done", "failed", "paused"]},
            "notes": {"type": "STRING"},
            "tool": {"type": "STRING"},
            "args_json": {"type": "STRING"},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": agent_os,
}
