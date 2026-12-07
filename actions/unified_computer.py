"""Unified Computer Use tool: multi-backend routing, async step-unlimited loop, resume & stop."""
from __future__ import annotations

import json
import logging
import threading
import uuid
from typing import Any

from core.computer_backend_router import select_backend
from core.unified_computer_loop import UnifiedComputerLoop
from core.unrestricted_mode import get_unrestricted_controller, trigger_kill_switch

_log = logging.getLogger("actions.unified_computer")

_ACTIONS = ("run_task", "resume_task", "status", "stop", "list_runs", "inspect_app")
_LOOP: UnifiedComputerLoop | None = None
_THREADS_LOCK = threading.Lock()
_ACTIVE_THREADS: dict[str, threading.Thread] = {}


def _get_loop() -> UnifiedComputerLoop:
    global _LOOP
    if _LOOP is None:
        _LOOP = UnifiedComputerLoop()
    return _LOOP


def active_run_ids() -> list[str]:
    with _THREADS_LOCK:
        alive = {rid: t for rid, t in _ACTIVE_THREADS.items() if t.is_alive()}
        _ACTIVE_THREADS.clear()
        _ACTIVE_THREADS.update(alive)
        return sorted(alive.keys())


def _spawn_background_run(
    run_id: str,
    fn,
    *,
    player: Any = None,
) -> None:
    def _worker() -> None:
        try:
            res = fn()
            _log.info(
                "unified_computer background run %s finished: status=%s steps=%s backend=%s",
                run_id,
                res.get("status"),
                res.get("steps_executed"),
                res.get("active_backend"),
            )
            if res.get("status") == "failed":
                last_err = ""
                for item in reversed(res.get("history") or []):
                    if item.get("error"):
                        last_err = str(item["error"])
                        break
                _log.warning("unified_computer run %s failed at step %s: %s", run_id, res.get("last_step"), last_err)
        except Exception as exc:
            _log.warning("unified_computer background run %s failed: %s", run_id, exc)
        finally:
            with _THREADS_LOCK:
                _ACTIVE_THREADS.pop(run_id, None)

    thread = threading.Thread(target=_worker, name=f"jarvis-unified-{run_id}", daemon=True)
    with _THREADS_LOCK:
        _ACTIVE_THREADS[run_id] = thread
    thread.start()


def unified_computer(parameters: dict[str, Any] | None = None, **context: Any) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().casefold()
    if action not in _ACTIONS:
        return json.dumps({"ok": False, "error": f"Unsupported action {action!r}; use {list(_ACTIONS)}."})

    loop = _get_loop()
    player = context.get("player")

    if action == "status":
        state = get_unrestricted_controller().state().to_dict()
        run_id = str(params.get("run_id") or "").strip()
        run_info = loop.get_run(run_id) if run_id else None
        if run_info is None:
            recent = loop.list_runs(limit=1)
            run_info = loop.get_run(recent[0]["run_id"]) if recent else None
        return json.dumps(
            {
                "ok": True,
                "unrestricted": state,
                "active_run_ids": active_run_ids(),
                "run": run_info,
            },
            ensure_ascii=False,
        )

    if action == "stop":
        reason = str(params.get("reason") or "unified_computer_stop")
        snap = trigger_kill_switch(reason=reason)
        return json.dumps(
            {
                "ok": True,
                "stopped": True,
                "active_run_ids": active_run_ids(),
                "state": snap.to_dict(),
            },
            ensure_ascii=False,
        )

    if action == "list_runs":
        limit = int(params.get("limit") or 20)
        return json.dumps({"ok": True, "runs": loop.list_runs(limit=limit)}, ensure_ascii=False)

    if action == "inspect_app":
        target_app = str(params.get("target_app") or params.get("app") or "").strip()
        goal = str(params.get("goal") or "")
        cdp = bool(params.get("cdp_available", False))
        uia_rich = params.get("uia_rich")
        decision = select_backend(
            app_name=target_app,
            goal=goal,
            uia_rich=uia_rich if isinstance(uia_rich, bool) else None,
            cdp_available=cdp,
        )
        return json.dumps(
            {
                "ok": True,
                "backend": decision.backend,
                "reason": decision.reason,
                "target_app": decision.target_app,
            },
            ensure_ascii=False,
        )

    if action == "resume_task":
        run_id = str(params.get("run_id") or "").strip()
        if not run_id:
            return json.dumps({"ok": False, "error": "run_id is required for resume_task."})
        raw_steps = params.get("max_steps")
        max_steps = int(raw_steps) if isinstance(raw_steps, int) and raw_steps > 0 else None
        if params.get("sync") is True:
            res = loop.resume(run_id, max_steps=max_steps, clear_stale_stop=True)
            return json.dumps({"ok": True, **res}, ensure_ascii=False)
        _spawn_background_run(
            run_id,
            lambda: loop.resume(run_id, max_steps=max_steps, clear_stale_stop=True),
            player=player,
        )
        return json.dumps(
            {
                "ok": True,
                "started": True,
                "background": True,
                "run_id": run_id,
                "message": "Run ripreso in background. Premi STOP o Ctrl+Alt+Esc per fermarlo.",
            },
            ensure_ascii=False,
        )

    # action == "run_task"
    goal = str(params.get("goal") or "").strip()
    if not goal:
        return json.dumps({"ok": False, "error": "goal is required for run_task."})
    target_app = str(params.get("target_app") or params.get("app") or "").strip()
    raw_steps = params.get("max_steps")
    max_steps = int(raw_steps) if isinstance(raw_steps, int) and raw_steps > 0 else None
    initial_backend = str(params.get("backend") or "").strip() or None
    decision = select_backend(app_name=target_app, goal=goal)
    chosen_backend = initial_backend or decision.backend
    run_id = str(params.get("run_id") or "").strip() or f"run_{uuid.uuid4().hex[:10]}"

    if params.get("sync") is True:
        res = loop.run(
            goal,
            target_app=target_app,
            max_steps=max_steps,
            run_id=run_id,
            initial_backend=chosen_backend,
            clear_stale_stop=True,
        )
        return json.dumps({"ok": True, **res}, ensure_ascii=False)

    _spawn_background_run(
        run_id,
        lambda: loop.run(
            goal,
            target_app=target_app,
            max_steps=max_steps,
            run_id=run_id,
            initial_backend=chosen_backend,
            clear_stale_stop=True,
        ),
        player=player,
    )
    return json.dumps(
        {
            "ok": True,
            "started": True,
            "background": True,
            "run_id": run_id,
            "backend": chosen_backend,
            "message": "Task avviato in background senza bloccare la coda. Premi STOP o Ctrl+Alt+Esc per fermarlo.",
        },
        ensure_ascii=False,
    )


TOOL = {
    "name": "unified_computer",
    "description": (
        "Full human-parity autonomous desktop operator: sees the screen via multimodal Vision + UIA "
        "and performs any action a human user can (click, double_click, right_click, drag, scroll, "
        "Unicode typing, hotkeys, open/focus apps, open URLs, clipboard, shell commands) across ANY "
        "Windows software in background without blocking the command queue, until goal completion "
        "or emergency STOP. Actions: run_task, resume_task, status, stop, list_runs, inspect_app."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_ACTIONS)},
            "goal": {"type": "STRING", "description": "Task objective to automate."},
            "target_app": {"type": "STRING", "description": "Executable or app name (e.g. blender.exe, notepad.exe)."},
            "run_id": {"type": "STRING", "description": "Run ID for status or resume_task."},
            "max_steps": {"type": "INTEGER", "description": "Optional explicit step budget."},
            "backend": {"type": "STRING", "description": "Optional initial backend override."},
            "limit": {"type": "INTEGER", "description": "Max history rows for list_runs."},
            "reason": {"type": "STRING", "description": "Stop reason for action='stop'."},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": unified_computer,
}
