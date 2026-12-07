"""Continuous, step-unlimited, self-healing Computer Use loop with SQLite checkpoints."""
from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.computer_backend_router import escalate_backend, select_backend
from core.unrestricted_mode import (
    get_unrestricted_controller,
    is_unrestricted_active,
    update_live_status,
)

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNS_DB = _ROOT / "data" / "computer_runs.db"
STANDARD_DEFAULT_MAX_STEPS = 12


@dataclass(frozen=True)
class StepResult:
    done: bool = False
    state_hash: str = ""
    output: str = ""
    error: str = ""
    uia_rich: bool | None = None
    app_name: str = ""


def _cu_emergency_stopped() -> bool:
    try:
        from core.computer_use import emergency_stop_triggered

        return bool(emergency_stop_triggered())
    except Exception:
        return False


def _probe_foreground_app() -> str:
    try:
        from core.computer_use import foreground_process

        _, proc = foreground_process()
        return proc
    except Exception:
        return ""


def _default_step_executor(
    step_index: int,
    backend: str,
    goal: str,
    context: dict[str, Any],
) -> StepResult:
    """Built-in probe/executor using real desktop/CUA/vision signals."""
    app_name = str(context.get("target_app") or "").strip()
    if not app_name:
        app_name = _probe_foreground_app()

    if backend == "cua_driver":
        from actions.cua_driver import cua_driver, get_active_pid, is_window_uia_rich

        if app_name and step_index == 1 and get_active_pid() is None:
            raw = cua_driver({"action": "attach", "name": app_name})
            attached_data = json.loads(raw) if raw.startswith("{") else {}
            if attached_data.get("ok"):
                raw = cua_driver({"action": "get_window_state"})
        elif get_active_pid() is not None:
            raw = cua_driver({"action": "get_window_state"})
        else:
            raw = cua_driver({"action": "get_desktop_state"})
        try:
            data = json.loads(raw)
        except ValueError:
            data = {"raw": raw}
        state_payload = str(data.get("output") or raw)
        # Hash semantic UI fields rather than transient snapshot_id
        semantic = state_payload
        try:
            inner = json.loads(state_payload)
            if isinstance(inner, dict):
                app_name = str(inner.get("app_name") or inner.get("window_title") or app_name)[:30]
                semantic = json.dumps(
                    {
                        "title": inner.get("window_title"),
                        "tree": inner.get("tree_markdown"),
                        "windows": inner.get("windows"),
                        "ok": data.get("ok"),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
        except ValueError:
            pass
        digest = hashlib.sha256(semantic.encode("utf-8", errors="replace")).hexdigest()[:12]
        rich = is_window_uia_rich(data) if ("output" in data or "tree_markdown" in data) else None
        return StepResult(
            done=False,
            state_hash=digest,
            output=raw[:500],
            error="" if data.get("ok", True) else str(data.get("error") or data.get("output") or ""),
            uia_rich=rich,
            app_name=app_name,
        )

    if backend == "vision_input":
        try:
            from core import computer_use

            meta = computer_use.screen_capture_metadata()
            digest = str(
                meta.get("perceptual_hash")
                or hashlib.sha256(json.dumps(meta, sort_keys=True).encode("utf-8")).hexdigest()[:12]
            )
            return StepResult(
                done=False,
                state_hash=digest,
                output=json.dumps(meta, ensure_ascii=False)[:500],
                app_name=app_name,
            )
        except Exception as exc:
            return StepResult(done=False, state_hash=f"err:{type(exc).__name__}", error=str(exc), app_name=app_name)

    # native_cli_ipc deterministic probe (do not forge per-step fake hashes)
    cwd = ""
    with contextlib.suppress(OSError):
        cwd = str(Path.cwd())
    digest = hashlib.sha256(f"{backend}:{cwd}:{goal}".encode()).hexdigest()[:12]
    return StepResult(
        done=True,
        state_hash=digest,
        output=f"native_cli_ipc ready in {cwd}",
        app_name=app_name,
    )


def _resolve_default_executor(use_vision_agent: bool) -> Callable[[int, str, str, dict[str, Any]], StepResult]:
    if use_vision_agent:
        with contextlib.suppress(Exception):
            from core.api_keys import gemini_api_key
            from core.human_computer_agent import HumanComputerAgent

            if gemini_api_key(_ROOT / "config"):
                return HumanComputerAgent()
    return _default_step_executor


class UnifiedComputerLoop:
    """Orchestrates continuous desktop/browser/CLI runs with anti-stall escalation and disk checkpoints."""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        stall_threshold: int = 3,
        step_delay_s: float | None = None,
        use_vision_agent: bool = True,
        step_executor: Callable[[int, str, str, dict[str, Any]], StepResult] | None = None,
        recovery_executor: Callable[[str, str, dict[str, Any]], bool] | None = None,
    ) -> None:
        self._db_path = Path(db_path) if db_path is not None else DEFAULT_RUNS_DB
        self._stall_threshold = max(2, int(stall_threshold))
        self._step_executor = step_executor or _resolve_default_executor(use_vision_agent)
        default_delay = 0.0 if step_executor is not None else (0.25 if self._step_executor is not _default_step_executor else 0.75)
        self._step_delay_s = max(0.0, float(step_delay_s)) if step_delay_s is not None else default_delay
        self._recovery_executor = recovery_executor
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS computer_runs (
                        run_id TEXT PRIMARY KEY,
                        goal TEXT NOT NULL,
                        target_app TEXT DEFAULT '',
                        status TEXT NOT NULL,
                        step_index INTEGER NOT NULL DEFAULT 0,
                        active_backend TEXT NOT NULL,
                        history_json TEXT NOT NULL DEFAULT '[]',
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def _save_run(
        self,
        *,
        run_id: str,
        goal: str,
        target_app: str,
        status: str,
        step_index: int,
        active_backend: str,
        history: list[dict[str, Any]],
        created_at: float | None = None,
    ) -> None:
        now = time.time()
        created = created_at or now
        payload = json.dumps(history[-100:], ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO computer_runs
                        (run_id, goal, target_app, status, step_index, active_backend, history_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id) DO UPDATE SET
                        target_app=excluded.target_app,
                        status=excluded.status,
                        step_index=excluded.step_index,
                        active_backend=excluded.active_backend,
                        history_json=excluded.history_json,
                        updated_at=excluded.updated_at
                    """,
                    (run_id, goal, target_app, status, step_index, active_backend, payload, created, now),
                )
                conn.commit()
            finally:
                conn.close()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM computer_runs WHERE run_id = ?", (run_id,)).fetchone()
            finally:
                conn.close()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "goal": row["goal"],
            "target_app": row["target_app"],
            "status": row["status"],
            "step_index": row["step_index"],
            "active_backend": row["active_backend"],
            "history": json.loads(row["history_json"] or "[]"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT run_id, goal, target_app, status, step_index, active_backend, updated_at "
                    "FROM computer_runs ORDER BY updated_at DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
            finally:
                conn.close()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            if not self._db_path.exists():
                return
            conn = self._connect()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()

    def run(
        self,
        goal: str,
        *,
        target_app: str = "",
        max_steps: int | None = None,
        run_id: str | None = None,
        initial_backend: str | None = None,
        start_step: int = 1,
        prior_history: list[dict[str, Any]] | None = None,
        created_at: float | None = None,
        clear_stale_stop: bool = False,
    ) -> dict[str, Any]:
        clean_goal = str(goal or "").strip()
        if not clean_goal:
            raise ValueError("goal must be non-empty")

        if clear_stale_stop:
            get_unrestricted_controller().clear_stale_emergency_stop()

        rid = run_id or f"run_{uuid.uuid4().hex[:10]}"
        current_backend = initial_backend or select_backend(app_name=target_app, goal=clean_goal).backend
        effective_max = max_steps if max_steps is not None else (None if is_unrestricted_active() else STANDARD_DEFAULT_MAX_STEPS)
        history: list[dict[str, Any]] = list(prior_history or [])
        stop_event = threading.Event()
        unregister_hook = get_unrestricted_controller().register_stop_hook(lambda _reason: stop_event.set())

        step_idx = max(1, int(start_step))
        last_state_hash = ""
        last_error = ""
        consecutive_no_change = 0
        recovery_attempted = False
        active_app = target_app
        status = "running"

        try:
            self._save_run(
                run_id=rid,
                goal=clean_goal,
                target_app=active_app,
                status="running",
                step_index=step_idx - 1,
                active_backend=current_backend,
                history=history,
                created_at=created_at,
            )

            while True:
                if stop_event.is_set() or _cu_emergency_stopped():
                    status = "stopped_by_user"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx - 1,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break

                if effective_max is not None and (step_idx - start_step) >= effective_max:
                    status = "max_steps_reached"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx - 1,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break

                update_live_status(
                    backend=current_backend,
                    app=active_app or "Desktop",
                    step=step_idx,
                    run_id=rid,
                )

                ctx = {
                    "run_id": rid,
                    "target_app": active_app,
                    "history": history[-10:],
                    "unrestricted": is_unrestricted_active(),
                }
                try:
                    result = self._step_executor(step_idx, current_backend, clean_goal, ctx)
                except Exception as exc:
                    err_msg = f"{type(exc).__name__}: {exc}"
                    history.append({
                        "step": step_idx,
                        "backend": current_backend,
                        "state_hash": "",
                        "output": "",
                        "error": err_msg[:240],
                        "done": False,
                        "uia_rich": None,
                    })
                    status = "failed"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break
                if result.app_name:
                    active_app = result.app_name

                history.append({
                    "step": step_idx,
                    "backend": current_backend,
                    "state_hash": result.state_hash,
                    "output": str(result.output or "")[:400],
                    "error": str(result.error or "")[:240],
                    "done": bool(result.done),
                    "uia_rich": result.uia_rich,
                })

                if stop_event.is_set() or _cu_emergency_stopped():
                    status = "stopped_by_user"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break

                if result.done:
                    status = "completed"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break

                # Anti-loop & stall detection
                if (result.state_hash and result.state_hash == last_state_hash) or (
                    result.error and result.error == last_error
                ):
                    consecutive_no_change += 1
                else:
                    consecutive_no_change = 1 if (result.state_hash or result.error or result.uia_rich is False) else 0
                    recovery_attempted = False

                last_state_hash = result.state_hash
                last_error = result.error

                self._save_run(
                    run_id=rid,
                    goal=clean_goal,
                    target_app=active_app,
                    status="running",
                    step_index=step_idx,
                    active_backend=current_backend,
                    history=history,
                    created_at=created_at,
                )

                needs_escalation = result.uia_rich is False or consecutive_no_change >= self._stall_threshold
                if needs_escalation:
                    if consecutive_no_change >= self._stall_threshold and not recovery_attempted and self._recovery_executor is not None:
                        recovery_attempted = True
                        with contextlib.suppress(Exception):
                            self._recovery_executor(current_backend, clean_goal, ctx)
                    reason = "uia_poor" if result.uia_rich is False else "stall_threshold"
                    next_backend = escalate_backend(current_backend, reason=reason)
                    if next_backend is not None and next_backend != current_backend:
                        history.append({
                            "step": step_idx,
                            "event": "backend_escalated",
                            "from": current_backend,
                            "to": next_backend,
                            "reason": reason,
                        })
                        current_backend = next_backend
                        consecutive_no_change = 0
                        last_state_hash = ""
                        last_error = ""
                        recovery_attempted = False
                    elif consecutive_no_change >= self._stall_threshold:
                        status = "stalled"
                        self._save_run(
                            run_id=rid,
                            goal=clean_goal,
                            target_app=active_app,
                            status=status,
                            step_index=step_idx,
                            active_backend=current_backend,
                            history=history,
                            created_at=created_at,
                        )
                        break

                step_idx += 1
                if self._step_delay_s > 0.0 and stop_event.wait(self._step_delay_s):
                    status = "stopped_by_user"
                    self._save_run(
                        run_id=rid,
                        goal=clean_goal,
                        target_app=active_app,
                        status=status,
                        step_index=step_idx - 1,
                        active_backend=current_backend,
                        history=history,
                        created_at=created_at,
                    )
                    break

            return {
                "run_id": rid,
                "goal": clean_goal,
                "target_app": active_app,
                "status": status,
                "steps_executed": step_idx - start_step + (1 if status in {"completed", "stalled"} else 0),
                "last_step": step_idx if status in {"completed", "stalled"} else step_idx - 1,
                "active_backend": current_backend,
                "history": history,
            }
        finally:
            unregister_hook()
            update_live_status(clear_run=True)

    def resume(
        self,
        run_id: str,
        *,
        max_steps: int | None = None,
        clear_stale_stop: bool = False,
    ) -> dict[str, Any]:
        saved = self.get_run(run_id)
        if saved is None:
            raise KeyError(f"Unknown computer run_id: {run_id}")
        next_step = int(saved.get("step_index") or 0) + 1
        return self.run(
            saved["goal"],
            target_app=saved.get("target_app") or "",
            max_steps=max_steps,
            run_id=run_id,
            initial_backend=saved.get("active_backend") or None,
            start_step=next_step,
            prior_history=saved.get("history") or [],
            created_at=saved.get("created_at"),
            clear_stale_stop=clear_stale_stop,
        )
