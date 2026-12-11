"""Execution half of the supervisor: the sequential runner and swarm mode (parallel threads); mixin of ``Supervisor``.

Shared helper module (not a tool): the plugin loader skips it. The global LLM semaphore itself lives in
``plugins.subagents`` (``_LLM_SLOTS``, sized by ``MAX_LLM_CONCURRENCY``) because the supervisor's model-call
path acquires it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import plugin_registry
from plugins._subagent_core import _now, _slug
from plugins.synthesizer import _SYNTH_ROLES

PLUGIN_HELPER = True

# Per-step retries (the failed step is redone with the error as feedback) before it is marked "failed_partial".
DEFAULT_MAX_RETRIES = 2
# Swarm mode: at most this many model calls run at once across every parallel task (Ollama / API rate limits).
MAX_LLM_CONCURRENCY = 2
_MAX_PARALLEL_TASKS = 8
_MAX_PARALLEL_WORKERS = 4
# The browser/desktop is one shared physical resource: two agents driving it at once would fight over it.
_PARALLEL_UNSAFE_ROLES = {"browser"}


class OrchestratorMixin:
    # -- swarm mode: independent tasks in parallel ------------------------------------------
    def normalize_parallel_tasks(self, tasks) -> list[dict]:
        """Validate ``tasks`` (list of ``{role, task}``, bare strings or a JSON string) into clean dicts."""
        if isinstance(tasks, str):
            try:
                tasks = json.loads(tasks)
            except ValueError:
                tasks = [t for t in re.split(r"[;\n]+", tasks) if t.strip()]
        if not isinstance(tasks, (list, tuple)) or not tasks:
            raise ValueError("tasks must be a non-empty list of {role, task}")
        if len(tasks) > _MAX_PARALLEL_TASKS:
            raise ValueError(f"at most {_MAX_PARALLEL_TASKS} parallel tasks are allowed (got {len(tasks)})")
        items = []
        for number, item in enumerate(tasks, 1):
            item = {"task": item} if isinstance(item, str) else item
            if not isinstance(item, dict) or not str(item.get("task") or "").strip():
                raise ValueError(f"task {number} has no 'task' text")
            role = str(item.get("role") or "researcher").strip().lower()
            if role not in self.roles:
                raise ValueError(f"task {number}: unknown role '{role}'; available: {', '.join(sorted(self.roles))}")
            if role in _PARALLEL_UNSAFE_ROLES:
                raise ValueError(f"task {number}: role '{role}' drives one shared browser/desktop and cannot run in parallel")
            items.append({"role": role, "task": str(item["task"]).strip()[:500]})
        return items

    def _parallel_update(self, project: str, mutate: Callable[[dict], None]) -> None:
        with self._plan_lock:
            plan = self.load_plan(project)
            mutate(plan)
            self.save_plan(plan)

    @staticmethod
    def _close_parallel_task(plan: dict, index: int, status: str) -> None:
        OrchestratorMixin._mark_parallel_task(plan, index, status)
        plan["queue"] = [q for q in plan.get("queue", []) if q.get("pindex") != index]

    @staticmethod
    def _mark_parallel_task(plan: dict, index: int, status: str) -> None:
        for entry in (plan.get("parallel") or {}).get("tasks", []):
            if entry["index"] == index:
                entry["status"] = status

    def _tmp_file(self, project: str, index: int | str) -> Path:
        return self._state_path(".tmp", _slug(project), f"{index}.md")

    def _parallel_task(self, project: str, index: int, item: dict, goal: str, total: int) -> dict:
        """One worker thread: runs the role on its part and keeps the output in its own temp file."""
        prompt = (f"{item['task']}\n\n(Part {index} of {total} of a larger goal; other agents handle the other parts "
                  f"in parallel, so do only this part. Overall goal: {goal})")
        closed = {"done": False}
        result: dict = {}
        try:
            self._parallel_update(project, lambda p: self._mark_parallel_task(p, index, "running"))
            attempt, feedback = 0, ""
            while True:
                last = attempt >= self.max_retries

                def after_step(plan: dict, step: dict, last: bool = last) -> None:
                    if step["status"] == "done" or last:
                        self._close_parallel_task(plan, index, step["status"])
                        closed["done"] = True

                result = self.delegate(item["role"], prompt + feedback, (), project, run=self._new_run(),
                                       _after_step=after_step)
                if result.get("ok") or result.get("interrupted") or last or "step_id" not in result:
                    break
                if result.get("degraded"):
                    if self._degraded:
                        break  # every provider is down: another attempt would only wait for the same failure
                    self._degraded = True
                attempt += 1
                feedback = f"\n\nThe previous attempt failed: {str(result.get('error', ''))[:300]}\nAvoid that failure."
                self._trace(project, "route", decision="retry", role=item["role"], attempt=attempt, parallel_task=index)
        except Exception as exc:  # noqa: BLE001 - one broken worker must not take the other threads down
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        status = "done" if result.get("ok") else ("interrupted" if result.get("interrupted") else "failed")
        output = result.get("output") or ""
        reported = self._reported_error(output) if status == "done" else ""
        if reported:
            # The agent finished but said a tool failed ("ERRORE: ..."): count it as failed, never as a result.
            status, result = "failed", {**result, "ok": False, "error": reported}
            self._parallel_update(project, lambda p: self._mark_parallel_task(p, index, "failed"))
        if not closed["done"]:
            # An interrupted task stays queued (like a sequential step), so `resume` can still replay it.
            close = self._mark_parallel_task if status == "interrupted" else self._close_parallel_task
            self._parallel_update(project, lambda p: close(p, index, status))
        body = (f"### Task {index} - {item['role']}: {item['task']}\n\n**Status:** {status}\n\n"
                + (output if result.get("ok") else f"FAILED: {result.get('error') or 'no output'}\n\n{output}").strip())
        try:
            self._atomic_write(self._tmp_file(project, index), self._redact(body))
        except (OSError, ValueError):
            pass  # the in-memory result below still feeds the synthesis
        self._trace(project, "parallel_task", index=index, role=item["role"], status=status, error=result.get("error"))
        return {"index": index, "role": item["role"], "task": item["task"], "status": status,
                "ok": status == "done", "interrupted": status == "interrupted",
                "output": output, "error": result.get("error"), "text": body}

    @staticmethod
    def _reported_error(output: str) -> str:
        """Reason from a line ``ERRORE: <message>`` in an agent's output ('' when it reported no error)."""
        match = re.search(r"(?im)^[\s>*_`#-]*ERRORE:[ \t]*(.*)$", output or "")
        return (match.group(1).strip(" *_`") or "tool error")[:300] if match else ""

    @staticmethod
    def _failure_reason(result: dict) -> str:
        reason = str(result.get("error") or "no output").strip().splitlines()
        return (reason[0] if reason else "no output")[:300]

    def start_parallel(self, goal: str, project: str, tasks, max_model_calls: int | None = None,
                       max_workers: int | None = None, kind: str | None = None, synth_role: str | None = None) -> dict:
        """Run independent ``tasks`` ([{role, task}, ...]) in parallel threads, then merge them into one report.

        - At most ``MAX_LLM_CONCURRENCY`` model calls are in flight at any time (global semaphore), so a third
          task waits for a free slot instead of overloading Ollama or tripping API rate limits (HTTP 429).
        - When the free RAM is low (``core.plugin_registry``) the tasks run one at a time instead of in parallel.
        - Each thread keeps its output in ``workspace/.tmp/<project>/<index>.md`` (1-based): no shared files.
        - The Synthesizer then writes ``<project folder>/final_report.md`` (Projects/<date>_<project>/).
        Sequential ``start()``/``resume()`` runs are untouched.
        """
        project = _slug(project)
        fail = {"ok": False, "status": "failed", "steps_run": 0, "report": "", "folder": ""}
        try:
            items = self.normalize_parallel_tasks(tasks)
        except ValueError as exc:
            return {**fail, "reason": str(exc)}
        synth_role = synth_role if synth_role in self.roles else next((r for r in _SYNTH_ROLES if r in self.roles), None)
        if synth_role is None:
            return {**fail, "reason": "no synthesizer role (architect or implementer) is available"}
        self._stop.clear()
        with self._count_lock:
            self._calls_total = 0
        self._max_calls = max(1, int(max_model_calls)) if max_model_calls else 20 * len(items) + 10
        workers = max(1, min(len(items), int(max_workers or _MAX_PARALLEL_WORKERS), _MAX_PARALLEL_WORKERS))
        workers, ram_reason = plugin_registry.parallel_workers(workers)
        with self._plan_lock:
            plan = self.load_plan(project)
            plan.update(goal=str(goal)[:1000], status="running", steps=[], revisions=0, started=_now(), reason="",
                        enforce_output=False, mode="parallel",
                        limits={"max_model_calls": self._max_calls, "workers": workers, "llm_slots": MAX_LLM_CONCURRENCY})
            plan["queue"] = [{"role": it["role"], "task": it["task"], "pindex": i} for i, it in enumerate(items, 1)]
            plan["queue"].append({"role": synth_role, "task": "synthesizer: merge the parallel results", "synth": True})
            plan["parallel"] = {"synthesizer": synth_role, "final_report": "", "tasks": [
                {"index": i, "role": it["role"], "task": it["task"][:120], "status": "queued"}
                for i, it in enumerate(items, 1)]}
            self._assign_folder(plan, str(goal), [*(it["role"] for it in items), synth_role], kind, legacy_ok=False)
            self.save_plan(plan)
        shutil.rmtree(self._state_path(".tmp", project), ignore_errors=True)
        self._trace(project, "parallel_start", tasks=len(items), workers=workers, llm_slots=MAX_LLM_CONCURRENCY,
                    **({"sequential_reason": ram_reason} if ram_reason else {}))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"swarm-{project}") as pool:
            futures = [pool.submit(self._parallel_task, project, i, it, str(goal), len(items))
                       for i, it in enumerate(items, 1)]
            results = [f.result() for f in futures]
        return self._finish_parallel(project, str(goal), results, synth_role)

    def resume_parallel(self, project: str, max_model_calls: int | None = None) -> dict:
        """Continue a swarm-mode plan that was interrupted or orphaned by a crash.

        Tasks already ``done`` keep their ``.tmp`` output; the others are run again and the synthesis is redone.
        """
        project = _slug(project)
        plan = self.load_plan(project)
        par = plan.get("parallel") or {}
        entries = {t["index"]: t for t in par.get("tasks", [])}
        queued = {q["pindex"]: q for q in plan.get("queue", []) if "pindex" in q}
        if not entries or not par.get("synthesizer"):
            return {"ok": False, "status": "failed", "error": f"project '{project}' is not a resumable swarm plan"}
        goal, total = str(plan.get("goal", "")), len(entries)
        self._stop.clear()
        with self._count_lock:
            self._calls_total = int(plan.get("model_calls", 0))
        self._max_calls = self._calls_total + (max(1, int(max_model_calls)) if max_model_calls else 20 * total + 10)
        results: dict[int, dict] = {}
        pending: list[int] = []
        for index, entry in sorted(entries.items()):
            tmp = self._tmp_file(project, index)
            if entry.get("status") == "done" and tmp.exists():
                results[index] = {"index": index, "role": entry["role"], "task": entry["task"], "status": "done", "ok": True,
                                  "interrupted": False, "output": "", "error": None,
                                  "text": tmp.read_text(encoding="utf-8")}
            else:
                pending.append(index)
        workers, _ = plugin_registry.parallel_workers(max(1, min(len(pending), _MAX_PARALLEL_WORKERS)))
        self._parallel_update(project, lambda p: p.update(status="running", reason=""))
        self._trace(project, "parallel_resume", pending=pending, kept=sorted(results))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"swarm-{project}") as pool:
            futures = {i: pool.submit(self._parallel_task, project, i,
                                      {"role": queued.get(i, entries[i])["role"], "task": queued.get(i, entries[i])["task"]},
                                      goal, total) for i in pending}
            for i, future in futures.items():
                results[i] = future.result()
        return self._finish_parallel(project, goal, [results[i] for i in sorted(results)], par["synthesizer"])

    def _finish_parallel(self, project: str, goal: str, results: list[dict], synth_role: str) -> dict:
        failed = [r for r in results if r["status"] == "failed"]
        interrupted = next((r for r in results if r["interrupted"]), None)
        status, reason, final = "completed", "", ""
        if interrupted or self._stop.is_set():
            status, reason = "interrupted", (interrupted or {}).get("error") or "stop requested"
        else:
            synth = self._synthesize(project, goal, results, synth_role)
            if synth.get("interrupted"):
                status, reason = "interrupted", synth["error"]
            elif not synth.get("path"):
                status, reason = "failed", f"final report not written: {synth.get('error')}"
            else:
                final = synth["path"]
                if failed:
                    status = "failed"
                    details = "; ".join(f"{r['index']}: {str(r['error'])[:80]}" for r in failed)
                    if len(failed) == len(results):
                        reason = f"all {len(results)} parallel tasks failed ({details}); final_report.md lists the failures"
                    else:
                        reason = f"{len(failed)}/{len(results)} parallel task(s) failed ({details}); partial final_report.md written"
                shutil.rmtree(self._state_path(".tmp", project), ignore_errors=True)
        with self._plan_lock:
            plan = self.load_plan(project)
            plan.update(status=status, reason=reason, model_calls=self._calls_total)
            self.save_plan(plan)
        if status == "completed":
            self._learn_procedure(plan)
        self._trace(project, "run_end", status=status, reason=reason, steps_run=len(results), model_calls=self._calls_total)
        report = self._write_report(plan)
        return {"ok": status == "completed", "status": status, "reason": reason, "steps_run": len(results),
                "report": report, "folder": plan.get("folder", ""), "final_report": final,
                "tasks": [{k: r[k] for k in ("index", "role", "task", "status")} for r in results]}

    def _execute(self, project: str, max_steps: int, max_model_calls: int) -> dict:
        self._stop.clear()
        self._max_calls = max(1, int(max_model_calls))
        max_steps = max(1, int(max_steps))
        plan = self.load_plan(project)
        plan.update(status="running", limits={"max_steps": max_steps, "max_model_calls": self._max_calls})
        self.save_plan(plan)
        status, reason, executed = "completed", "", 0
        partial: list[str] = []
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
            if "team" in plan["queue"][0] and "role" not in plan["queue"][0]:
                ok = self._expand_team(project, plan)
                self.save_plan(plan)
                if not ok:
                    status, reason = "failed", "team plan produced no steps"
                    break
                continue
            item = plan["queue"][0]
            refs = [f"step:{s['id']}" for s in plan["steps"] if s["status"] == "done"][-3:]
            task = item["task"]
            if item.get("feedback"):
                task += f"\n\nThe previous attempt failed: {item['feedback']}\nAvoid that failure."
            result = self.delegate(item["role"], task, refs, project, run=self._new_run())
            plan = self.load_plan(project)
            plan["model_calls"] = self._calls_total
            if result.get("interrupted"):
                status, reason = "interrupted", result["error"]
                self.save_plan(plan)
                break
            if not result.get("ok"):
                attempts = int(item.get("attempts", 0)) + 1
                # With every provider down a retry cannot succeed: skip it once the outage has been seen.
                hopeless = bool(result.get("degraded")) and self._degraded
                if result.get("degraded"):
                    self._degraded = True
                if attempts <= self.max_retries and not hopeless:
                    # Conditional routing: redo the failed step with the failure as feedback.
                    plan["queue"][0] = dict(item, attempts=attempts, feedback=str(result.get("error", ""))[:300])
                    self._trace(project, "route", decision="retry", role=item["role"], attempt=attempts)
                    self.save_plan(plan)
                    continue
            plan["queue"].pop(0)
            executed += 1
            self._stamp_checkpoint(plan)
            if result.get("ok"):
                if item["role"] == "reviewer":
                    rejection = self._route_after_review(project, plan, plan["steps"][-1])
                    if rejection:
                        self.save_plan(plan)
                        self._write_artifact(project, plan["steps"][-1])
                        status, reason = "failed", rejection
                        break
                self.save_plan(plan)
                self._write_artifact(project, plan["steps"][-1])
            else:
                # Retries exhausted: the step is kept as "failed_partial" and the run goes on with the rest.
                self._mark_failed_partial(plan, item, result)
                partial.append(f"{item['role']}: {self._failure_reason(result)}")
                self._trace(project, "route", decision="failed_partial", role=item["role"], error=result.get("error"))
                self.save_plan(plan)
        plan = self.load_plan(project)
        if partial and status == "completed":
            status = "failed"
            reason = f"{len(partial)} step(s) failed_partial ({'; '.join(p[:100] for p in partial)}); report still produced"
        plan.update(status=status, reason=reason, model_calls=self._calls_total)
        if status == "completed" and plan.get("enforce_output"):
            gap = self._output_gap(plan)
            if gap:
                status, reason = "failed", gap
                plan.update(status=status, reason=reason)
        self.save_plan(plan)
        if status == "completed":
            self._learn_procedure(plan)
        final = self._ensure_final_report(project, plan) if status == "failed" else ""
        self._trace(project, "run_end", status=status, reason=reason, steps_run=executed, model_calls=self._calls_total)
        report = self._write_report(plan)
        return {"ok": status == "completed", "status": status, "reason": reason, "steps_run": executed,
                "report": report, "folder": plan.get("folder", ""), **({"final_report": final} if final else {})}

    @staticmethod
    def _mark_failed_partial(plan: dict, item: dict, result: dict) -> None:
        step_id = result.get("step_id")
        step = next((s for s in plan["steps"] if s.get("id") == step_id), None) if step_id else None
        if step is None:  # the failure happened before a step was recorded (e.g. unknown role)
            step = {"id": len(plan["steps"]) + 1, "role": item.get("role", "?"), "task": str(item.get("task", ""))[:500],
                    "output": "", "error": result.get("error"), "files": {}, "skipped": [], "sources": {},
                    "finished": _now()}
            plan["steps"].append(step)
        step["status"] = "failed_partial"

    @staticmethod
    def _stamp_checkpoint(plan: dict) -> None:
        """Marker written with every finished step so a crashed run (OOM, reboot) can be recognised and resumed."""
        plan["checkpoint"] = {
            "ts": _now(), "steps_done": sum(1 for s in plan["steps"] if s.get("status") == "done"),
            "steps_total": len(plan["steps"]), "queue_left": len(plan.get("queue") or []), "pid": os.getpid(),
        }
