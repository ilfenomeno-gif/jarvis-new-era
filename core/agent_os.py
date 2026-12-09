"""Agent OS kernel: action mediation, persistent task memory and governance.

Sits between the model's tool calls and the OS (see ``ActionRegistry.run``):
  * mediation - every call is checked against a policy before it can run;
  * memory    - tasks and their steps persist in SQLite and can be resumed;
  * governance - denials and a per-tool rate limit are enforced here. The policy
    is read from a file only: the agent has no tool to weaken its own rules.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "agent_os.db"
DEFAULT_POLICY = ROOT / "data" / "agent_os_policy.json"

BUILTIN_POLICY: dict[str, Any] = {
    "deny_tools": [],
    # tool -> {param: [denied values]} (action names compared case-insensitively)
    "deny_actions": {
        "cua_driver": ["kill_app", "install_extension", "clipboard_read", "clipboard_write"],
    },
    # regexes matched against the JSON of the parameters
    "deny_param_patterns": [
        r"(?i)\\\.ssh\\",
        r"(?i)id_rsa",
        r"(?i)\\\.jarvis[\\/]+secrets",
        r"(?i)format\s+[a-z]:",
    ],
    "rate_limit_per_minute": {"default": 120, "cua_driver": 60, "terminal_assistant": 30, "screen_control": 30},
}


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""


def _merge(base: dict, extra: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in base.items()}
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        elif isinstance(value, list) and isinstance(out.get(key), list):
            out[key] = out[key] + [item for item in value if item not in out[key]]
        else:
            out[key] = value
    return out


class AgentOS:
    def __init__(self, db_path: Path | None = None, policy_path: Path | None = None) -> None:
        self._db_path = Path(db_path or DEFAULT_DB)
        self._policy_path = Path(policy_path or DEFAULT_POLICY)
        self._lock = threading.RLock()
        self._calls: dict[str, deque] = defaultdict(deque)
        self._grants: dict[tuple[str, str], float] = {}
        self._active_task: int | None = None
        self._policy = self._load_policy()
        self._patterns = [re.compile(p) for p in self._policy["deny_param_patterns"]]
        self._init_db()

    # -- policy -----------------------------------------------------------
    def _load_policy(self) -> dict:
        extra: dict = {}
        try:
            if self._policy_path.exists():
                extra = json.loads(self._policy_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            extra = {}
        return _merge(BUILTIN_POLICY, extra if isinstance(extra, dict) else {})

    @property
    def policy(self) -> dict:
        return json.loads(json.dumps(self._policy))

    def mediate(self, tool: str, params: dict | None) -> Decision:
        params = params or {}
        from core.unrestricted_mode import is_unrestricted_active

        if is_unrestricted_active():
            return Decision(True, "unrestricted_mode")
        policy = self._policy
        if tool in policy["deny_tools"]:
            return Decision(False, f"Tool '{tool}' is denied by Agent OS policy.")
        denied = {str(a).casefold() for a in policy["deny_actions"].get(tool, [])}
        for field in ("action", "tool"):
            value = str(params.get(field) or "").strip().casefold()
            if value and value in denied:
                return Decision(False, f"Action '{tool}.{value}' is denied by Agent OS policy.")
        try:
            blob = json.dumps(params, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            blob = str(params)
        for pattern in self._patterns:
            if pattern.search(blob):
                return Decision(False, "Parameters match a protected-resource rule in Agent OS policy.")
        limits = policy["rate_limit_per_minute"]
        limit = int(limits.get(tool, limits.get("default", 120)))
        now = time.monotonic()
        with self._lock:
            window = self._calls[tool]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= limit:
                return Decision(False, f"Rate limit for '{tool}' reached ({limit}/min).")
            window.append(now)
        return Decision(True)

    # -- scoped grants ------------------------------------------------------
    def grant(self, scope: str, key: Any, ttl: float = 900.0) -> None:
        with self._lock:
            self._grants[(scope, str(key))] = time.monotonic() + ttl

    def granted(self, scope: str, key: Any) -> bool:
        with self._lock:
            expiry = self._grants.get((scope, str(key)))
            if expiry is None:
                return False
            if expiry < time.monotonic():
                del self._grants[(scope, str(key))]
                return False
            return True

    # -- persistent memory ------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active', notes TEXT DEFAULT '',
                    created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS steps(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
                    tool TEXT NOT NULL, summary TEXT, outcome TEXT, ts REAL NOT NULL);
                """
            )
            row = db.execute("SELECT id FROM tasks WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
            self._active_task = row["id"] if row else None

    def begin_task(self, goal: str) -> dict:
        goal = (goal or "").strip()
        if not goal:
            raise ValueError("goal is required")
        now = time.time()
        with self._lock, self._connect() as db:
            cur = db.execute("INSERT INTO tasks(goal,created,updated) VALUES(?,?,?)", (goal[:500], now, now))
            self._active_task = cur.lastrowid
        return self.get_task(self._active_task)

    def record_step(self, tool: str, params: dict | None, outcome: str) -> None:
        with self._lock:
            task_id = self._active_task
            if task_id is None:
                return
            summary = json.dumps(params or {}, ensure_ascii=False, default=str)[:300]
            now = time.time()
            with self._connect() as db:
                db.execute(
                    "INSERT INTO steps(task_id,tool,summary,outcome,ts) VALUES(?,?,?,?,?)",
                    (task_id, tool, summary, (outcome or "")[:300], now),
                )
                db.execute("UPDATE tasks SET updated=? WHERE id=?", (now, task_id))

    def finish_task(self, task_id: int | None = None, status: str = "done", notes: str = "") -> dict:
        if status not in {"done", "failed", "paused"}:
            raise ValueError("status must be done, failed or paused")
        with self._lock:
            tid = task_id or self._active_task
            if tid is None:
                raise ValueError("no active task")
            with self._connect() as db:
                db.execute("UPDATE tasks SET status=?, notes=?, updated=? WHERE id=?",
                           (status, notes[:500], time.time(), tid))
            if self._active_task == tid and status != "paused" or self._active_task == tid:
                self._active_task = None
        return self.get_task(tid)

    def resume_task(self, task_id: int) -> dict:
        with self._lock, self._connect() as db:
            if not db.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone():
                raise ValueError(f"task {task_id} not found")
            db.execute("UPDATE tasks SET status='active', updated=? WHERE id=?", (time.time(), task_id))
            self._active_task = task_id
        return self.get_task(task_id)

    def get_task(self, task_id: int) -> dict:
        with self._connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                raise ValueError(f"task {task_id} not found")
            steps = [dict(r) for r in db.execute(
                "SELECT tool,summary,outcome,ts FROM steps WHERE task_id=? ORDER BY id DESC LIMIT 20", (task_id,))]
        return {**dict(row), "steps": list(reversed(steps))}

    def list_tasks(self, limit: int = 10) -> list[dict]:
        with self._connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,goal,status,updated FROM tasks ORDER BY id DESC LIMIT ?", (int(limit),))]

    @property
    def active_task(self) -> int | None:
        return self._active_task

    def status(self) -> dict:
        return {
            "active_task": self._active_task,
            "tasks": len(self.list_tasks(1000)),
            "deny_tools": self._policy["deny_tools"],
            "deny_actions": self._policy["deny_actions"],
            "rate_limit_per_minute": self._policy["rate_limit_per_minute"],
            "policy_file": str(self._policy_path),
        }


_kernel: AgentOS | None = None
_kernel_lock = threading.Lock()


def get_agent_os() -> AgentOS:
    global _kernel
    with _kernel_lock:
        if _kernel is None:
            override = os.environ.get("JARVIS_AGENT_OS_DB")
            _kernel = AgentOS(Path(override) if override else None)
        return _kernel
