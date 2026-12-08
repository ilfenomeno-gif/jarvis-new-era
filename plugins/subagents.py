"""Sub-agent supervisor: role-based delegation with per-role tool allowlists.

Design notes (the why):
- Roles are plain markdown in prompts/agents/ so they can be edited without code.
  Each file declares its tools in a ``## Tools`` section; a tool not listed there
  is denied, so a prompt-injected reviewer cannot gain write access.
- Models are not required to support native tool calling: the agent replies with a
  JSON object ``{"tool": "...", "args": {...}}`` and the supervisor executes it.
- Every file operation goes through fs_sandbox (same roots and blocks); the
  supervisor only writes its own state under workspace/.plan, .artifacts, .reports.
- Secrets are redacted from everything that is persisted or returned.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from plugins import _agent_llm
from plugins.fs_sandbox import FsSandbox

from core.paths import get_base_path, get_writable_path

BASE_DIR = get_writable_path()
ROLES_DIR = get_base_path() / "prompts" / "agents"

_MAX_TOOL_STEPS = 6
_MAX_TOOL_RESULT_CHARS = 6000
_MAX_CONTEXT_CHARS = 4000
_PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_URL_RE = re.compile(r"https?://[^\s)>\]\"'`]+")

PLUGIN = {
    "name": "subagents",
    "description": (
        "Delegate work to specialised sub-agents (researcher, architect, implementer, "
        "reviewer, prompt_engineer) and keep a persistent project plan. action='delegate' "
        "runs one role on a task; action='roles' lists roles; action='plan' shows a "
        "project's plan. Sub-agents can only use the tools declared for their role."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "delegate | roles | plan | start | resume | stop"},
            "role": {"type": "STRING", "description": "Role name (for delegate)"},
            "task": {"type": "STRING", "description": "Task for the role (for delegate)"},
            "project": {"type": "STRING", "description": "Project slug, default 'adhoc'"},
            "max_steps": {"type": "INTEGER", "description": "Step limit for start/resume (default 12)"},
            "max_model_calls": {"type": "INTEGER", "description": "Model-call budget (default 60)"},
            "context_refs": {
                "type": "STRING",
                "description": "Comma-separated refs: 'step:<id>' or a workspace file path",
            },
        },
        "required": ["action"],
    },
    # Needs provider API keys from the Jarvis environment and runs model calls.
    "sandboxed": False,
}

_TOOL_DOCS = {
    "web_research.search": '{"query": str, "max_results": int, "topic": "general|news|finance"}',
    "web_research.fetch": '{"url": str, "max_chars": int}',
    "fs_sandbox.mkdir": '{"path": str}',
    "fs_sandbox.write_file": '{"path": str, "content": str, "overwrite": bool}',
    "fs_sandbox.append_file": '{"path": str, "content": str}',
    "fs_sandbox.read_file": '{"path": str, "max_bytes": int}',
    "fs_sandbox.list_dir": '{"path": str}',
}
_FS_PATH_KEYS = ("path", "src", "dst")
_FS_ARG_KEYS = {"path", "content", "overwrite", "src", "dst", "max_bytes"}
_WRITE_TOOLS = {"fs_sandbox.write_file", "fs_sandbox.append_file"}


@dataclass(frozen=True)
class Role:
    name: str
    prompt: str
    tools: tuple[str, ...]


def load_roles(directory: Path = ROLES_DIR) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    if not directory.is_dir():
        return roles
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        tools: list[str] = []
        in_tools = False
        for line in text.splitlines():
            if line.startswith("## "):
                in_tools = line[3:].strip().lower() == "tools"
            elif in_tools and line.lstrip().startswith("- "):
                tools.append(line.lstrip()[2:].strip().strip("`"))
        roles[path.stem] = Role(path.stem, text, tuple(tools))
    return roles


def _slug(value: str) -> str:
    value = str(value or "").strip() or "adhoc"
    if not _PROJECT_RE.match(value):
        raise ValueError("project must match [A-Za-z0-9][A-Za-z0-9_-]{0,63}")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_json(text: str) -> dict | None:
    """First JSON object in ``text`` (models often wrap it in prose or fences)."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


class Interrupted(Exception):
    """Raised between model calls when a stop was requested or a budget is spent."""


class Supervisor:
    def __init__(
        self,
        sandbox: FsSandbox | None = None,
        roles: dict[str, Role] | None = None,
        config: dict | None = None,
        provider_factory: Callable | None = None,
        web=None,
    ) -> None:
        self.sandbox = sandbox or FsSandbox()
        self.root = Path(self.sandbox.roots[0])
        self.roles = roles if roles is not None else load_roles()
        self.config = config if config is not None else _agent_llm.load_agent_config()
        self._factory = provider_factory or _agent_llm.build_provider
        self._web = web
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._calls_total = 0
        self._max_calls: int | None = None

    # -- helpers ------------------------------------------------------------
    def _web_module(self):
        if self._web is None:
            from plugins import web_research

            self._web = web_research
        return self._web

    def _provider(self, role: str):
        return _agent_llm.provider_for_role(role, self.config, self._factory)

    @staticmethod
    def _redact(text: str) -> str:
        for key, value in os.environ.items():
            if len(value) >= 8 and (key.endswith(("_API_KEY", "_TOKEN", "_SECRET"))):
                text = text.replace(value, "[redacted]")
        return text

    def _state_path(self, kind: str, *parts: str) -> Path:
        target = self.root.joinpath(kind, *parts)
        real = os.path.realpath(target)
        if not os.path.normcase(real).startswith(os.path.normcase(os.path.realpath(self.root)) + os.sep):
            raise ValueError("state path escapes the workspace")
        return Path(real)

    def _atomic_write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp, path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    # -- plan persistence -----------------------------------------------------
    def load_plan(self, project: str) -> dict:
        path = self._state_path(".plan", f"{_slug(project)}.json")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"project": _slug(project), "goal": "", "status": "new", "created": _now(), "steps": []}

    def save_plan(self, plan: dict) -> None:
        plan["updated"] = _now()
        path = self._state_path(".plan", f"{_slug(plan['project'])}.json")
        with self._lock:
            self._atomic_write(path, json.dumps(plan, ensure_ascii=False, indent=2))

    # -- context ----------------------------------------------------------------
    def _build_context(self, refs, project: str) -> str:
        chunks: list[str] = []
        for ref in refs or ():
            ref = str(ref).strip()
            if not ref:
                continue
            if ref.startswith("step:"):
                step = next((s for s in self.load_plan(project)["steps"] if str(s["id"]) == ref[5:]), None)
                text = (step or {}).get("output") or "(no such step output)"
            else:
                read = self.sandbox.execute("read_file", path=f"{project}/{ref}" if not Path(ref).is_absolute() else ref, max_bytes=4000)
                text = read.get("content") if read["ok"] else f"(unreadable: {read['error']})"
            chunks.append(f"### {ref}\n{text}")
        return "\n\n".join(chunks)[:_MAX_CONTEXT_CHARS]

    # -- tool execution -----------------------------------------------------------
    def _exec_tool(self, role: Role, name: str, args: dict, project: str, run: dict) -> dict:
        if name not in role.tools:
            return {"ok": False, "error": f"tool '{name}' is not declared for role '{role.name}'"}
        if not isinstance(args, dict):
            return {"ok": False, "error": "args must be an object"}
        if name.startswith("web_research."):
            web = self._web_module()
            if name.endswith(".search"):
                result = web.search(args.get("query", ""), args.get("max_results", 5), str(args.get("topic") or "general"))
                for item in result.get("results", []):
                    run["sources"].setdefault(item["url"], item.get("title", ""))
            else:
                result = web.fetch(args.get("url", ""), args.get("max_chars", 8000))
                if result.get("ok"):
                    run["sources"].setdefault(result["url"], "")
            return result
        if name.startswith("fs_sandbox."):
            action = name.split(".", 1)[1]
            params = {k: v for k, v in args.items() if k in _FS_ARG_KEYS}
            for key in _FS_PATH_KEYS:
                value = params.get(key)
                if isinstance(value, str):
                    # Models often prefix paths with the sandbox root; the project folder is added below.
                    value = params[key] = re.sub(r"^(?:\./)?workspace[/\\]+", "", value)
                if isinstance(value, str) and value and not Path(value).is_absolute():
                    params[key] = f"{project}/{value}"
            existed = self._exists(params.get("path"))
            result = self.sandbox.execute(action, **params)
            if not result["ok"] and action == "write_file" and existed and not params.get("overwrite"):
                skipped = run.setdefault("skipped", [])
                if params["path"] not in skipped:
                    skipped.append(params["path"])
            if result["ok"] and action in {"write_file", "append_file", "mkdir", "copy", "move"}:
                for path in result["paths"][:50]:
                    kind = "modified" if (existed and action in {"write_file", "append_file"}) else "created"
                    run["files"].setdefault(path, kind)
            return result
        return {"ok": False, "error": f"unknown tool '{name}'"}

    def _exists(self, path) -> bool:
        if not isinstance(path, str):
            return False
        try:
            return os.path.exists(self.sandbox._resolve(path if Path(path).is_absolute() else path))
        except Exception:
            return False

    # -- the agent loop ---------------------------------------------------------------
    def _system_prompt(self, role: Role) -> str:
        catalog = "\n".join(f"- {t}: args {_TOOL_DOCS.get(t, '{}')}" for t in role.tools)
        return (
            f"{role.prompt}\n\n---\nTOOL PROTOCOL\n"
            "To use a tool reply with ONLY a JSON object: {\"tool\": \"<name>\", \"args\": {...}}. "
            "You will receive the result and may call again. When finished reply with your final "
            "answer as plain markdown (no tool JSON). Allowed tools:\n"
            f"{catalog or '- (none)'}\n"
            "Paths are relative to the project folder. Never print secrets."
        )

    def _agent_turn(self, role: Role, task: str, context: str, project: str, run: dict) -> dict:
        provider = self._provider(role.name)
        if provider is None:
            return {"ok": False, "error": f"no provider available for role '{role.name}' (set DEEPSEEK_API_KEY or configure config/subagents.json)"}
        messages = [
            {"role": "system", "content": self._system_prompt(role)},
            {"role": "user", "content": f"{task}\n\n{('Context:' + chr(10) + context) if context else ''}".strip()},
        ]
        try:
            wrote = False
            for _ in range(_MAX_TOOL_STEPS + 1):
                self._before_model_call(run)
                reply = provider.chat(messages)
                run["model_calls"] += 1
                self._calls_total += 1
                call = _extract_json(reply)
                if call and isinstance(call.get("tool"), str):
                    wrote = wrote or call["tool"] in _WRITE_TOOLS
                    result = self._exec_tool(role, call["tool"], call.get("args") or {}, project, run)
                    encoded = self._redact(json.dumps(result, ensure_ascii=False))[:_MAX_TOOL_RESULT_CHARS]
                    messages.append({"role": "assistant", "content": reply})
                    messages.append({"role": "user", "content": f"TOOL RESULT for {call['tool']}:\n{encoded}"})
                    continue
                if role.name == "implementer" and not wrote:
                    # Local models sometimes answer in prose; "completed" without files would be a lie.
                    return {"ok": False, "error": "implementer did not call a write tool", "output": self._redact(reply)}
                return {"ok": True, "output": self._redact(reply)}
        except Interrupted as exc:
            return {"ok": False, "error": str(exc), "interrupted": True}
        except _agent_llm.ProviderError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": f"tool step limit ({_MAX_TOOL_STEPS}) reached without a final answer"}

    def _before_model_call(self, run: dict) -> None:
        if self._stop.is_set():
            raise Interrupted("stop requested")
        if self._max_calls is not None and self._calls_total >= self._max_calls:
            raise Interrupted(f"model-call budget ({self._max_calls}) exhausted")

    @staticmethod
    def _new_run() -> dict:
        return {"model_calls": 0, "files": {}, "sources": {}}

    @staticmethod
    def _parse_assumptions(output: str) -> list[str]:
        items: list[str] = []
        in_section = False
        for line in output.splitlines():
            if line.startswith("#"):
                in_section = "assumption" in line.lower()
            elif in_section and line.lstrip().startswith("- "):
                item = line.lstrip()[2:].strip()
                if item and item.lower() != "none":
                    items.append(item)
        return items

    # -- public API -----------------------------------------------------------------------
    def delegate(self, role: str, task: str, context_refs=(), project: str = "adhoc", run: dict | None = None) -> dict:
        try:
            project = _slug(project)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        spec = self.roles.get(str(role))
        if spec is None:
            return {"ok": False, "error": f"unknown role '{role}'; available: {', '.join(sorted(self.roles))}"}
        if not str(task or "").strip():
            return {"ok": False, "error": "task is required"}
        run = run if run is not None else self._new_run()
        before_files = set(run["files"])
        before_skipped = set(run.get("skipped", []))
        before_sources = set(run["sources"])
        result = self._agent_turn(spec, str(task), self._build_context(context_refs, project), project, run)
        if result.get("interrupted"):
            return result  # nothing recorded: the step stays queued and is retried on resume
        step = {
            "id": len(self.load_plan(project)["steps"]) + 1,
            "role": spec.name,
            "task": str(task)[:500],
            "status": "done" if result["ok"] else "failed",
            "output": result.get("output", ""),
            "error": result.get("error"),
            "files": {p: k for p, k in run["files"].items() if p not in before_files},
            "skipped": [p for p in run.get("skipped", []) if p not in before_skipped],
            "sources": {u: t for u, t in run["sources"].items() if u not in before_sources},
            "finished": _now(),
        }
        plan = self.load_plan(project)
        plan["steps"].append(step)
        self.save_plan(plan)
        result.update(role=spec.name, step_id=step["id"], files=step["files"], model_calls=run["model_calls"])
        result["assumptions"] = self._parse_assumptions(result.get("output", ""))
        result["sources"] = sorted(set(step["sources"]) | set(_URL_RE.findall(result.get("output", ""))))
        return result

    # -- long runs ------------------------------------------------------------------------
    DEFAULT_PIPELINE = ("researcher", "architect", "implementer", "reviewer")

    def stop(self) -> None:
        self._stop.set()

    def _plan_steps(self, goal: str) -> list[dict]:
        """Ask the supervisor model for a step list; fall back to the default pipeline."""
        provider = self._provider("supervisor")
        steps: list[dict] = []
        if provider is not None:
            try:
                reply = provider.chat([
                    {"role": "system", "content": "Split the goal into 2-8 ordered steps. Reply ONLY with JSON "
                     '{"steps":[{"role":"<role>","task":"<task>"}]}. Roles: ' + ", ".join(sorted(self.roles))},
                    {"role": "user", "content": goal},
                ])
                self._calls_total += 1
                data = _extract_json(reply) or {}
                for item in data.get("steps", []):
                    if isinstance(item, dict) and item.get("role") in self.roles and str(item.get("task", "")).strip():
                        steps.append({"role": item["role"], "task": str(item["task"])[:500]})
            except _agent_llm.ProviderError:
                steps = []
        return steps or [{"role": r, "task": f"{r} step for: {goal}"} for r in self.DEFAULT_PIPELINE if r in self.roles]

    def start(self, goal: str, project: str, steps: list[dict] | None = None,
              max_steps: int = 12, max_model_calls: int = 60) -> dict:
        """Create (or restart) a plan queue for ``goal`` and run it."""
        project = _slug(project)
        self._calls_total = 0
        plan = self.load_plan(project)
        plan.update(goal=str(goal)[:1000], status="running", steps=[], queue=[])
        plan["queue"] = [s for s in (steps or self._plan_steps(goal)) if s.get("role") in self.roles]
        plan["model_calls"] = self._calls_total
        self.save_plan(plan)
        return self._execute(project, max_steps, max_model_calls)

    def resume(self, project: str, max_steps: int = 12, max_model_calls: int = 60) -> dict:
        """Continue from the checkpoint: finished steps are kept, the queue is replayed."""
        project = _slug(project)
        plan = self.load_plan(project)
        if plan.get("status") == "new":
            return {"ok": False, "error": f"no plan for project '{project}'"}
        self._calls_total = int(plan.get("model_calls", 0))
        return self._execute(project, max_steps, max_model_calls)

    def _execute(self, project: str, max_steps: int, max_model_calls: int) -> dict:
        self._stop.clear()
        self._max_calls = max(1, int(max_model_calls))
        max_steps = max(1, int(max_steps))
        plan = self.load_plan(project)
        plan.update(status="running", limits={"max_steps": max_steps, "max_model_calls": self._max_calls})
        self.save_plan(plan)
        status, reason, executed = "completed", "", 0
        while True:
            plan = self.load_plan(project)
            if not plan.get("queue"):
                break
            if self._stop.is_set():
                status, reason = "interrupted", "stop requested"
                break
            if executed >= max_steps:
                status, reason = "interrupted", f"step limit ({max_steps}) reached"
                break
            item = plan["queue"][0]
            refs = [f"step:{s['id']}" for s in plan["steps"] if s["status"] == "done"][-3:]
            result = self.delegate(item["role"], item["task"], refs, project, run=self._new_run())
            plan = self.load_plan(project)
            plan["model_calls"] = self._calls_total
            if result.get("interrupted"):
                status, reason = "interrupted", result["error"]
                self.save_plan(plan)
                break
            plan["queue"].pop(0)
            executed += 1
            self.save_plan(plan)
            if result.get("ok"):
                self._write_artifact(project, plan["steps"][-1])
            else:
                status, reason = "failed", result.get("error", "")
                break
        plan = self.load_plan(project)
        plan.update(status=status, reason=reason, model_calls=self._calls_total)
        self.save_plan(plan)
        report = self._write_report(plan)
        return {"ok": status == "completed", "status": status, "reason": reason, "steps_run": executed, "report": report}

    def _write_artifact(self, project: str, step: dict) -> None:
        path = self._state_path(".artifacts", project, f"step-{step['id']}-{step['role']}.md")
        self._atomic_write(path, step.get("output", ""))

    def _write_report(self, plan: dict) -> str:
        files: dict[str, str] = {}
        skipped: list[str] = []
        sources: dict[str, str] = {}
        assumptions: list[str] = []
        for step in plan["steps"]:
            files.update(step.get("files", {}))
            skipped += step.get("skipped", [])
            sources.update(step.get("sources", {}))
            sources.update({u: "" for u in _URL_RE.findall(step.get("output", ""))})
            assumptions += self._parse_assumptions(step.get("output", ""))
        roles = sorted({s["role"] for s in plan["steps"]})
        lines = [
            f"# Report: {plan['project']}", "",
            f"- Status: **{plan['status']}**" + (f" ({plan['reason']})" if plan.get("reason") else ""),
            f"- Generated: {_now()}", "", "## Goal", plan.get("goal", ""), "", "## Roles involved",
            *(f"- {r}" for r in roles or ["(none)"]), "", "## Files created/modified",
            *(f"- {k}: `{p}`" for p, k in files.items() or [("-", "none")]), "",
            "## Files skipped (already exist)",
            *([f"- `{p}`" for p in dict.fromkeys(skipped)] or ["- none"]), "",
            "## Sources",
            *(f"- [{t or u}]({u})" for u, t in sources.items() or [("none", "")]), "", "## Assumptions",
            *(f"- {a}" for a in dict.fromkeys(assumptions) or ["none"]), "", "## Steps",
            *(f"- {s['id']}. {s['role']} - {s['status']}: {s['task'][:120]}" for s in plan["steps"]),
        ]
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self._state_path(".reports", f"{stamp}.md")
        n = 1
        while path.exists():
            n += 1
            path = self._state_path(".reports", f"{stamp}-{n}.md")
        self._atomic_write(path, self._redact("\n".join(lines)))
        return str(path)


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


_RUNS: dict[str, tuple[Supervisor, threading.Thread]] = {}


def _start_background(project: str, target: Callable[[Supervisor], dict], supervisor: Supervisor) -> dict:
    existing = _RUNS.get(project)
    if existing and existing[1].is_alive():
        return {"ok": False, "error": f"project '{project}' is already running"}

    def worker() -> None:
        try:
            target(supervisor)
        except Exception as exc:  # noqa: BLE001 - recorded in the plan, never silent
            plan = supervisor.load_plan(project)
            plan.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
            supervisor.save_plan(plan)
            supervisor._write_report(plan)

    thread = threading.Thread(target=worker, name=f"subagents-{project}", daemon=True)
    _RUNS[project] = (supervisor, thread)
    thread.start()
    return {"ok": True, "started": project}


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action", "")).strip().lower()
    try:
        supervisor = Supervisor()
        project = parameters.get("project") or "adhoc"
        limits = {
            "max_steps": _int(parameters.get("max_steps"), 12),
            "max_model_calls": _int(parameters.get("max_model_calls"), 60),
        }
        if action == "roles":
            return _json({"ok": True, "roles": {n: list(r.tools) for n, r in supervisor.roles.items()}})
        if action == "plan":
            return _json({"ok": True, "plan": supervisor.load_plan(project)})
        if action == "delegate":
            refs = [r for r in str(parameters.get("context_refs") or "").split(",") if r.strip()]
            result = supervisor.delegate(parameters.get("role", ""), parameters.get("task", ""), refs, project)
            return _json(result)
        if action == "start":
            goal = str(parameters.get("task") or "").strip()
            if not goal:
                return _json({"ok": False, "error": "task (the goal) is required"})
            _slug(project)
            return _json(_start_background(project, lambda s: s.start(goal, project, **limits), supervisor))
        if action == "resume":
            _slug(project)
            return _json(_start_background(project, lambda s: s.resume(project, **limits), supervisor))
        if action == "stop":
            entry = _RUNS.get(_slug(project))
            if not entry or not entry[1].is_alive():
                return _json({"ok": False, "error": "no running project with that name"})
            entry[0].stop()
            return _json({"ok": True, "stopping": project})
        return _json({"ok": False, "error": "subagents supports delegate, roles, plan, start, resume, stop"})
    except Exception as exc:  # noqa: BLE001 - structured error, never silent
        return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
