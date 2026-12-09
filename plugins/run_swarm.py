"""run_swarm: lets Gemini Live drive the sub-agent Supervisor (plugins/subagents.py) in one call."""

from __future__ import annotations

import json
from pathlib import Path

PLUGIN = {
    "name": "run_swarm",
    "description": (
        "Run the multi-agent supervisor (researcher/architect/implementer/reviewer/browser) on a goal and "
        "return its final report. Use for deep research, complex projects, or when the user asks for the supervisor."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "goal": {"type": "STRING", "description": "The objective to achieve."},
            "project_name": {"type": "STRING", "description": "Project folder name (workspace/<project_name>)."},
            "roles": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Roles to use. Default: researcher, implementer, reviewer.",
            },
            "max_steps": {"type": "INTEGER", "description": "Step budget (default 12)."},
            "max_model_calls": {"type": "INTEGER", "description": "Model-call budget (default 60)."},
        },
        "required": ["goal", "project_name"],
    },
    "sandboxed": False,
}

DEFAULT_ROLES = ("researcher", "implementer", "reviewer")
MAX_REPORT_CHARS = 6000


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _roles(value) -> list[str]:
    if isinstance(value, str):
        value = [r for r in value.replace(";", ",").split(",")]
    roles = [str(r).strip().lower() for r in (value or []) if str(r).strip()]
    return roles or list(DEFAULT_ROLES)


def _int(value, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _read_report(path: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(text) > MAX_REPORT_CHARS:
        text = text[:MAX_REPORT_CHARS] + "\n...[report truncated; full text in the report file]"
    return text


def run(parameters: dict, player=None, session_memory=None) -> str:
    goal = str(parameters.get("goal") or "").strip()
    project = str(parameters.get("project_name") or parameters.get("project") or "").strip()
    if not goal:
        return _json({"ok": False, "error": "goal is required"})
    if not project:
        return _json({"ok": False, "error": "project_name is required"})
    try:
        from plugins import subagents

        sup = subagents.Supervisor(memory=subagents._default_memory())
        roles = _roles(parameters.get("roles"))
        unknown = [r for r in roles if r not in sup.roles]
        if unknown:
            return _json({"ok": False, "error": f"unknown roles: {', '.join(unknown)}", "available": sorted(sup.roles)})
        steps = [{"role": r, "task": f"{r} step for: {goal}"} for r in roles]
        result = sup.start(
            goal,
            project,
            steps=steps,
            max_steps=_int(parameters.get("max_steps"), 12),
            max_model_calls=_int(parameters.get("max_model_calls"), 60),
        )
        report_path = str(result.get("report") or "")
        return _json({
            "ok": bool(result.get("ok")),
            "status": result.get("status"),
            "reason": result.get("reason", ""),
            "steps_run": result.get("steps_run"),
            "report_path": report_path,
            "report": _read_report(report_path) if report_path else "",
        })
    except Exception as exc:  # noqa: BLE001 - structured error back to the model
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
