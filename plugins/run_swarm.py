"""run_swarm: lets Gemini Live drive the sub-agent Supervisor (plugins/subagents.py).

The run happens in a background thread so the Live tool call returns immediately; on completion the
user is notified through the plugin speech channel (`player.request_say`, same Live injection used by
the task orchestrator notifications) and the UI log.
"""

from __future__ import annotations

import json
import threading

from plugins import _workspace_layout as _layout
from plugins.fs_sandbox import FsSandbox

PLUGIN = {
    "name": "run_swarm",
    "description": (
        "Start the multi-agent supervisor (researcher/architect/implementer/reviewer/browser) in background on a goal. "
        "Returns at once; the user is notified with the report path when done. Projects live in "
        "workspace/Projects/<date>_<project_name>/. action='index' rebuilds workspace/INDEX.md."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start (default) | index (rebuild workspace/INDEX.md)"},
            "goal": {"type": "STRING", "description": "The objective to achieve."},
            "project_name": {"type": "STRING", "description": "Project name (workspace/Projects/<date>_<project_name>)."},
            "project_type": {"type": "STRING", "description": "'code' | 'research' (default: detected from the goal)."},
            "roles": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Roles to use. Default: researcher, implementer, reviewer.",
            },
            "max_steps": {"type": "INTEGER", "description": "Step budget (default 12)."},
            "max_model_calls": {"type": "INTEGER", "description": "Model-call budget (default 60)."},
        },
        "required": [],
    },
    "sandboxed": False,
}

DEFAULT_ROLES = ("researcher", "implementer", "reviewer")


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


def _notification(project: str, outcome: dict) -> str:
    report = outcome.get("report") or "non disponibile"
    folder = f" Cartella del progetto: {outcome['folder']}." if outcome.get("folder") else ""
    if outcome.get("ok"):
        state = "completato con successo"
    else:
        state = f"terminato con stato '{outcome.get('status', 'failed')}'"
        if outcome.get("reason"):
            state += f" ({str(outcome['reason'])[:200]})"
    return (
        "Informa brevemente l'utente, in italiano, che il task del supervisore (swarm) "
        f"per il progetto '{project}' è {state}. Percorso del report: {report}.{folder} "
        "Non inventare contenuti del report e non invocare strumenti."
    )


def _notify(player, project: str, outcome: dict) -> None:
    """Best effort: a failing UI/Live channel must never break the worker thread."""
    text = _notification(project, outcome)
    log = getattr(player, "write_log", None)
    if callable(log):
        try:
            log(f"SYS: Swarm '{project}' {outcome.get('status', 'failed')}. Report: {outcome.get('report') or 'n/d'}")
        except Exception:  # noqa: BLE001
            pass
    say = getattr(player, "request_say", None)
    if callable(say):
        try:
            say(text)
        except Exception:  # noqa: BLE001
            pass


def _worker(sup, goal: str, project: str, steps: list[dict], limits: dict, player, kind=None) -> None:
    try:
        result = sup.start(goal, project, steps=steps, kind=kind, **limits)
        outcome = {
            "ok": bool(result.get("ok")),
            "status": result.get("status"),
            "reason": result.get("reason", ""),
            "report": str(result.get("report") or ""),
            "folder": str(result.get("folder") or ""),
        }
    except Exception as exc:  # noqa: BLE001 - recorded, reported, never propagated to the UI
        outcome = {"ok": False, "status": "failed", "reason": f"{type(exc).__name__}: {exc}", "report": "", "folder": ""}
        try:
            plan = sup.load_plan(project)
            plan.update(status="failed", reason=outcome["reason"])
            sup.save_plan(plan)
            outcome["folder"] = str(plan.get("folder") or "")
            outcome["report"] = str(sup._write_report(plan) or "")
        except Exception:  # noqa: BLE001
            pass
    _notify(player, project, outcome)


def _index() -> str:
    path = _layout.update_index(FsSandbox().roots[0])
    return _json({"ok": True, "index": str(path)})


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action") or "start").strip().lower()
    if action == "index":
        try:
            return _index()
        except Exception as exc:  # noqa: BLE001
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    if action != "start":
        return _json({"ok": False, "error": "action must be 'start' or 'index'"})
    goal = str(parameters.get("goal") or "").strip()
    project = str(parameters.get("project_name") or parameters.get("project") or "").strip()
    if not goal:
        return _json({"ok": False, "error": "goal is required"})
    if not project:
        return _json({"ok": False, "error": "project_name is required"})
    kind = str(parameters.get("project_type") or "").strip() or None
    try:
        from plugins import subagents

        project = subagents._slug(project)
        existing = subagents._RUNS.get(project)
        if existing and existing[1].is_alive():
            return _json({"ok": False, "error": f"project '{project}' is already running"})
        sup = subagents.Supervisor(memory=subagents._default_memory())
        roles = _roles(parameters.get("roles"))
        unknown = [r for r in roles if r not in sup.roles]
        if unknown:
            return _json({"ok": False, "error": f"unknown roles: {', '.join(unknown)}", "available": sorted(sup.roles)})
        steps = [{"role": r, "task": f"{r} step for: {goal}"} for r in roles]
        limits = {
            "max_steps": _int(parameters.get("max_steps"), 12),
            "max_model_calls": _int(parameters.get("max_model_calls"), 60),
        }
        thread = threading.Thread(
            target=_worker,
            args=(sup, goal, project, steps, limits, player, kind),
            name=f"run-swarm-{project}",
            daemon=True,
        )
        subagents._RUNS[project] = (sup, thread)  # lets `subagents stop` interrupt it
        thread.start()
        return _json({
            "ok": True,
            "started": project,
            "message": "Task avviato in background con successo. Ti avviserò al termine.",
        })
    except Exception as exc:  # noqa: BLE001 - structured error back to the model
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
