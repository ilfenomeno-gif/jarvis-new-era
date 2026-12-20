"""run_swarm: lets Gemini Live drive the sub-agent Supervisor (plugins/subagents.py).

The run happens in a background thread so the Live tool call returns immediately; on completion the
user is notified through the plugin speech channel (`player.request_say`, same Live injection used by
the task orchestrator notifications) and the UI log.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from core import task_queue
from plugins import _workspace_layout as _layout
from plugins.fs_sandbox import FsSandbox

# PLUGIN must stay a static literal (parsed without importing), so the schema enum repeats this list;
# tests/test_run_swarm.py checks both against prompts/agents/*.md.
VALID_ROLES = ("researcher", "architect", "implementer", "reviewer", "browser", "prompt_engineer", "plugin_writer")

PLUGIN = {
    "name": "run_swarm",
    "description": (
        "Start the multi-agent supervisor (researcher/architect/implementer/reviewer/browser) in background on a goal. "
        "Returns at once; the user is notified with the report path when done. Projects live in "
        "workspace/Projects/<date>_<project_name>/. action='index' rebuilds workspace/INDEX.md and re-indexes the long-term memory. "
        "action='status' reports running tasks (count, elapsed seconds, progress %, current step) or the last 3 finished; "
        "action='queue' lists every job of the central background queue (running, waiting, finished). "
        "action='parallel' runs several independent tasks at the same time (one thread each, max 2 model calls at once) "
        "and merges them into final_report.md: pass `tasks`. action='resume' continues a task interrupted by a crash "
        "(status lists these as `orphaned`)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start (default) | parallel (same job on several items at once) | status (running tasks) | resume (continue an orphaned/interrupted project_name) | index (rebuild workspace/INDEX.md and the memory_rag index) | queue (all background jobs: running, waiting, done)"},
            "goal": {"type": "STRING", "description": "The objective to achieve."},
            "tasks": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "role": {"type": "STRING", "enum": ["researcher", "architect", "implementer", "reviewer", "prompt_engineer"], "description": "Default researcher. Never 'browser'."},
                        "task": {"type": "STRING", "description": "What this one thread must do, e.g. 'Analizza BTC'."},
                    },
                    "required": ["task"],
                },
                "description": "Only for action='parallel': one entry per item, e.g. [{role:'researcher', task:'BTC'}, {role:'researcher', task:'ETH'}]. Max 8.",
            },
            "project_name": {"type": "STRING", "description": "Project name (workspace/Projects/<date>_<project_name>)."},
            "project_type": {"type": "STRING", "description": "'code' | 'research' (default: detected from the goal)."},
            "roles": {
                "type": "ARRAY",
                "items": {"type": "STRING", "enum": ["researcher", "architect", "implementer", "reviewer", "browser", "prompt_engineer", "plugin_writer"]},
                "description": "researcher | architect | implementer | reviewer | browser | prompt_engineer | plugin_writer. ONLY these; no 'writer'/'critic'. Default: researcher, implementer, reviewer.",
            },
            "max_steps": {"type": "INTEGER", "description": "Step budget (default 12)."},
            "max_model_calls": {"type": "INTEGER", "description": "Model-call budget (default 60)."},
        },
        "required": [],
    },
    "sandboxed": False,
}

DEFAULT_ROLES = ("researcher", "implementer", "reviewer")

# Safety net for roles the model still invents: map them instead of failing the whole run.
ROLE_ALIASES = {
    "writer": "implementer", "coder": "implementer", "developer": "implementer", "editor": "implementer",
    "critic": "reviewer", "checker": "reviewer", "tester": "reviewer", "qa": "reviewer",
    "planner": "architect", "designer": "architect",
    "searcher": "researcher", "analyst": "researcher",
}


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _roles(value) -> list[str]:
    if isinstance(value, str):
        value = [r for r in value.replace(";", ",").split(",")]
    roles: list[str] = []
    for raw in value or []:
        role = str(raw).strip().lower()
        role = ROLE_ALIASES.get(role, role)
        if role and role not in roles:
            roles.append(role)
    return roles or list(DEFAULT_ROLES)


def _alias_task_roles(value):
    """Same safety net as ``_roles`` for the per-task roles of action='parallel'."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value
    if not isinstance(value, list):
        return value
    return [dict(t, role=ROLE_ALIASES.get(str(t["role"]).strip().lower(), t["role"]))
            if isinstance(t, dict) and t.get("role") else t for t in value]


def _int(value, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _notification(project: str, outcome: dict) -> str:
    report = outcome.get("report") or "non disponibile"
    folder = f" Cartella del progetto: {outcome['folder']}." if outcome.get("folder") else ""
    if outcome.get("final_report"):
        folder += f" Report finale unito: {outcome['final_report']}."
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


NOTIFY_DELAY_S = 1.5  # lets the HUD show the finished bar and the local model release resources before Gemini speaks
CHROME_BAN_MARKER = "Chrome usage is banned"  # a task stopped by the user's Chrome ban is never announced by voice
_NOTIFYING: set[str] = set()  # finished tasks waiting for their spoken notification: no longer "running" for the UI


def _notify(player, project: str, outcome: dict) -> None:
    """Best effort: a failing UI/Live channel must never break the worker thread."""
    text = _notification(project, outcome)
    _NOTIFYING.add(project)
    try:
        _log_active(player)
        log = getattr(player, "write_log", None)
        if callable(log):
            try:
                log(f"SYS: Swarm '{project}' {outcome.get('status', 'failed')}. Report: {outcome.get('report') or 'n/d'}")
            except Exception:  # noqa: BLE001
                pass
        say = getattr(player, "request_say", None)
        if callable(say) and CHROME_BAN_MARKER not in str(outcome.get("reason") or ""):
            time.sleep(NOTIFY_DELAY_S)
            try:
                say(text)
            except Exception:  # noqa: BLE001
                pass
    finally:
        _NOTIFYING.discard(project)


def _worker(sup, goal: str, project: str, steps: list[dict], limits: dict, player, kind=None, tasks=None, resume=False) -> None:
    _STARTED[project] = _now()  # the run may have waited in the queue: elapsed time counts from the real start
    try:
        if resume:
            result = sup.resume(project, **{k: v for k, v in limits.items() if v is not None})
        elif tasks:
            result = sup.start_parallel(goal, project, tasks, kind=kind, max_model_calls=limits.get("max_model_calls"))
        else:
            result = sup.start(goal, project, steps=steps, kind=kind, **limits)
        outcome = {
            "ok": bool(result.get("ok")),
            "status": result.get("status"),
            "reason": result.get("reason", ""),
            "report": str(result.get("report") or ""),
            "folder": str(result.get("folder") or ""),
            "final_report": str(result.get("final_report") or ""),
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
    task_queue.mark_job(ok=outcome["ok"] or (outcome.get("status") == "interrupted" and task_queue.is_cancelled()),
                        error=None if outcome["ok"] else str(outcome.get("reason") or outcome.get("status") or ""),
                        output=outcome.get("final_report") or outcome.get("report"))
    _notify(player, project, outcome)


def _index(player=None) -> str:
    root = FsSandbox().roots[0]
    path = _layout.update_index(root)
    out = {"ok": True, "index": str(path)}
    try:  # long-term memory (RAG): action='index' also forces a full re-index; never fails the INDEX.md rebuild
        from plugins import memory_rag

        out["memory"] = memory_rag.index_job(workspace=Path(root), force=True, player=player)
    except Exception as exc:  # noqa: BLE001
        out["memory"] = {"ok": False, "error": str(exc)}
    return _json(out)


# -- status monitor ---------------------------------------------------------------------------
_STARTED: dict[str, float] = {}  # fallback start time (thread launch) when the plan has no timestamp


def _now() -> float:
    return time.time()


def _stamp(value) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _active_runs(exclude_current: bool = False) -> list[tuple[str, object]]:
    from plugins import subagents

    me = task_queue.current_job() or threading.current_thread()
    return [
        (project, sup) for project, (sup, thread) in list(subagents._RUNS.items())
        if thread.is_alive() and project not in _NOTIFYING and not (exclude_current and thread is me)
    ]


def _describe(project: str, plan: dict, running: bool) -> dict:
    steps, queue = plan.get("steps") or [], plan.get("queue") or []
    done = sum(1 for s in steps if s.get("status") == "done")
    total = len(steps) + len(queue)
    start = _stamp(plan.get("started")) or _STARTED.get(project) or _stamp(plan.get("created"))
    end = _now() if running else (_stamp(plan.get("updated")) or _now())
    head = queue[0] if queue else None
    current = None
    if running and head:
        current = f"{head.get('role') or 'team:' + str(head.get('team'))}: {str(head.get('task', ''))[:120]}"
    info = {
        "project_name": project,
        "status": "running" if running else plan.get("status", "unknown"),
        "elapsed_time": round(max(0.0, end - start), 1) if start else None,
        "progress_percentage": round(done / total * 100, 1) if total else 0.0,
        "steps_done": done,
        "steps_total": total,
        "current_step": current,
    }
    parallel = _parallel_info(plan)
    if parallel:
        info["parallel"] = parallel
        if running and parallel["finished"] < parallel["total"]:
            live = [f"{t['role']}: {t['task'][:40]}" for t in parallel["tasks"] if t["status"] == "running"]
            info["current_step"] = f"{parallel['finished']}/{parallel['total']} completati" + (f" - in corso: {', '.join(live)}" if live else "")
    if not running:
        info.update(reason=plan.get("reason", ""), report=plan.get("report", ""))
        if parallel and parallel.get("final_report"):
            info["final_report"] = parallel["final_report"]
    return info


def _parallel_info(plan: dict) -> dict | None:
    """Per-thread view of a swarm-mode plan: ``finished`` counts done and failed tasks ("2/3 completati")."""
    par = plan.get("parallel")
    tasks = par.get("tasks") if isinstance(par, dict) else None
    if not tasks:
        return None
    return {
        "total": len(tasks),
        "finished": sum(1 for t in tasks if t.get("status") in ("done", "failed")),
        "running": sum(1 for t in tasks if t.get("status") == "running"),
        "tasks": [{"index": t.get("index"), "role": t.get("role"), "task": str(t.get("task", ""))[:80],
                   "status": t.get("status")} for t in tasks],
        "final_report": par.get("final_report", ""),
    }


def _recent_finished(limit: int = 3) -> list[dict]:
    plans = []
    for path in Path(FsSandbox().roots[0], ".plan").glob("*.json"):
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if plan.get("status") in (None, "new") or not plan.get("project"):
            continue
        plans.append(plan)
    plans.sort(key=lambda p: _stamp(p.get("updated")) or 0.0, reverse=True)
    # A plan still marked "running" with no live thread died with the previous process.
    return [_describe(p["project"], dict(p, status="interrupted" if p["status"] == "running" else p["status"]), False)
            for p in plans[:limit]]


def _orphans() -> list[dict]:
    """Plans left "running" by a dead process: nothing is executing them, they can be continued with action='resume'."""
    live = {p for p, _ in _active_runs()}
    found = []
    for item in _recent_finished(limit=50):
        if item["status"] == "interrupted" and item["project_name"] not in live:
            plan = _load_plan_file(item["project_name"])
            if plan.get("status") == "running":
                item["resume_hint"] = f"run_swarm action='resume' project_name='{item['project_name']}'"
                found.append(item)
    return found


def _load_plan_file(project: str) -> dict:
    try:
        return json.loads(Path(FsSandbox().roots[0], ".plan", f"{project}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _job_for(project: str):
    from plugins import subagents

    entry = subagents._RUNS.get(project)
    job = entry[1] if entry else None
    return job if isinstance(job, task_queue.Job) else None


def status(include_recent: bool = False) -> str:
    """Live view of the background tasks: how many, for how long and how far along.

    The last 3 finished plans are added when nothing is running, or always with ``include_recent``
    (the HUD widget needs them to tell how a task that just ended finished while others still run).
    Orphaned "running" plans (crash, reboot, OOM) are listed with the ``action='resume'`` call that continues them.
    """
    active = []
    for project, sup in _active_runs():
        try:
            plan = sup.load_plan(project)
        except Exception:  # noqa: BLE001 - a plan being rewritten must not break the monitor
            plan = {}
        info = _describe(project, plan, True)
        job = _job_for(project)
        if job is not None and job.status == task_queue.PENDING:
            info.update(status="queued", current_step="In coda: in attesa di uno slot libero", elapsed_time=0.0)
        if job is not None:
            info["job_id"] = job.id
        active.append(info)
    out: dict = {"ok": True, "active_processes": len(active), "processes": active}
    if not active or include_recent:
        out["recent"] = _recent_finished()
    queue = task_queue.get_job_manager().snapshot()
    if queue["pending"] or queue["running"]:
        out["queue"] = {"pending": queue["pending"], "running": queue["running"], "message": task_queue.describe_queue(queue)}
    orphans = _orphans()
    if orphans:
        out["orphaned"] = orphans
        out["message"] = ("Signore, ci sono task rimasti a metà (probabile crash o riavvio): "
                          + ", ".join(o["project_name"] for o in orphans)
                          + ". Posso riprenderli con action='resume'.")
    return _json(out)


def _log_active(player) -> None:
    """Show the live number of running swarm tasks in the UI log (best effort)."""
    log = getattr(player, "write_log", None)
    if callable(log):
        try:
            log(f"SYS: Swarm attivi: {len(_active_runs(exclude_current=True))}")
        except Exception:  # noqa: BLE001
            pass


def _track_in_ui(player, project: str) -> None:
    """Ask the HUD to show a live progress widget for the task (it marshals itself onto the Qt thread)."""
    task_queue.track_in_ui(player, project)


def _job_progress(project: str, sup) -> dict:
    """Live progress of a running swarm job, read from its plan (the job queue shows it as-is)."""
    try:
        plan = sup.load_plan(project)
    except Exception:  # noqa: BLE001 - a plan being rewritten must not break the monitor
        plan = {}
    info = _describe(project, plan, True)
    extra = {k: info[k] for k in ("steps_done", "steps_total", "parallel") if k in info}
    return {"progress": info["progress_percentage"], "current_step": info["current_step"], "extra": extra}


def _launch(sup, project: str, worker_args: tuple, player):
    """Queue the swarm on the central job queue; ``subagents._RUNS`` keeps the (supervisor, job) pair for stop/status."""
    from plugins import subagents

    stop = getattr(sup, "stop", None)
    job = task_queue.get_job_manager().enqueue(
        f"Swarm {project}", _worker, *worker_args, kind="swarm", key=project,
        on_cancel=stop if callable(stop) else None, progress_source=lambda: _job_progress(project, sup))
    subagents._RUNS[project] = (sup, job)  # lets `subagents stop` interrupt it
    _STARTED[project] = _now()
    _log_active(player)
    _track_in_ui(player, project)
    return job


def _speak_missing_key(player):
    """Voice callback for the self-healing flow: asks the user for a key the supervisor could not find."""
    def ask(key: str, message: str) -> None:
        log = getattr(player, "write_log", None)
        say = getattr(player, "request_say", None)
        for fn, text in ((log, f"SYS: {message}"), (say, message)):
            if callable(fn):
                try:
                    fn(text)
                except Exception:  # noqa: BLE001
                    pass
    return ask


def _resume(parameters: dict, player) -> str:
    project = str(parameters.get("project_name") or parameters.get("project") or "").strip()
    if not project:
        return _json({"ok": False, "error": "project_name is required"})
    try:
        from plugins import subagents

        project = subagents._slug(project)
        existing = subagents._RUNS.get(project)
        if existing and existing[1].is_alive():
            return _json({"ok": False, "error": f"project '{project}' is already running"})
        sup = subagents.Supervisor(memory=subagents._default_memory())
        plan = sup.load_plan(project)
        if plan.get("status") in (None, "new") or not plan.get("goal"):
            return _json({"ok": False, "error": f"no plan to resume for project '{project}'"})
        if plan.get("status") == "completed":
            return _json({"ok": False, "error": f"project '{project}' is already completed"})
        sup.on_missing_key = _speak_missing_key(player)
        limits = {"max_steps": _int(parameters.get("max_steps"), 12), "max_model_calls": _int(parameters.get("max_model_calls"), 60)}
        _launch(sup, project, (sup, str(plan["goal"]), project, [], limits, player, None, None, True), player)
        return _json({"ok": True, "resumed": project, "message": "Task ripreso dal checkpoint. Ti avviserò al termine."})
    except Exception as exc:  # noqa: BLE001
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action") or "start").strip().lower()
    if action == "status":
        try:
            return status(include_recent=bool(parameters.get("include_recent")))
        except Exception as exc:  # noqa: BLE001
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    if action == "index":
        try:
            return _index(player)
        except Exception as exc:  # noqa: BLE001
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    if action in ("queue", "queue_status"):
        return _json(dict(task_queue.get_job_manager().snapshot(), message=task_queue.describe_queue()))
    if action not in ("start", "parallel", "resume"):
        return _json({"ok": False, "error": "action must be 'start', 'parallel', 'resume', 'status', 'queue' or 'index'"})
    if action == "resume":
        return _resume(parameters, player)
    parallel = action == "parallel"
    raw_tasks = parameters.get("tasks")
    goal = str(parameters.get("goal") or "").strip()
    if parallel and not goal and isinstance(raw_tasks, list):
        goal = "; ".join(str(t.get("task") if isinstance(t, dict) else t) for t in raw_tasks)[:500]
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
        sup.on_missing_key = _speak_missing_key(player)
        tasks = None
        if parallel:
            try:
                tasks = sup.normalize_parallel_tasks(_alias_task_roles(raw_tasks))
            except ValueError as exc:
                return _json({"ok": False, "error": str(exc), "available": [r for r in sorted(sup.roles) if r != "browser"]})
            steps, limits = [], {"max_model_calls": parameters.get("max_model_calls")}
            if limits["max_model_calls"] is not None:
                limits["max_model_calls"] = _int(limits["max_model_calls"], 60)
        else:
            roles = _roles(parameters.get("roles"))
            unknown = [r for r in roles if r not in sup.roles]
            if unknown:
                return _json({"ok": False, "error": f"unknown roles: {', '.join(unknown)}", "available": sorted(sup.roles)})
            steps = [{"role": r, "task": f"{r} step for: {goal}"} for r in roles]
            limits = {
                "max_steps": _int(parameters.get("max_steps"), 12),
                "max_model_calls": _int(parameters.get("max_model_calls"), 60),
            }
        _launch(sup, project, (sup, goal, project, steps, limits, player, kind, tasks), player)
        message = (f"Swarm avviato: {len(tasks)} task in parallelo (al massimo {subagents.MAX_LLM_CONCURRENCY} chiamate "
                   "al modello alla volta), poi sintesi in final_report.md. Ti avviserò al termine."
                   if tasks else "Task avviato in background con successo. Ti avviserò al termine.")
        return _json({"ok": True, "started": project, "message": message, **({"tasks": len(tasks)} if tasks else {})})
    except Exception as exc:  # noqa: BLE001 - structured error back to the model
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
