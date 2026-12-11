"""Reporting half of the supervisor: merging the parallel temp files, the anti-hallucination filter and the
reports (mixin of ``Supervisor``).

Shared helper module (not a tool): the plugin loader skips it.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from plugins import _agent_llm
from plugins import _workspace_layout as _layout
from plugins._subagent_core import Interrupted, _URL_RE, _now, _slug

PLUGIN_HELPER = True

_SYNTH_EXCERPT_CHARS = 2500
_SYNTH_ROLES = ("architect", "implementer")
# Reserved placeholder domains are never a real source: a synthesized line citing one is a hallucination.
_PLACEHOLDER_URL_LINE = re.compile(r"(?im)^.*\bexample\.(?:com|org|net)\b.*(?:\r?\n|$)")
# Model excuses (English and Italian) are noise, not findings.
_APOLOGY_LINE = re.compile(
    r"(?im)^[ \t>*_-]*(?:i['’]?m sorry|i am sorry|sorry,|i apologi[sz]e|my apologies|unfortunately,? i (?:was|am|could|can)|"
    r"as an ai\b|i (?:cannot|can['’]?t|could not|couldn['’]?t) (?:access|browse|read|retrieve|provide)|"
    r"mi dispiace|scusa(?:te|mi)?\b|purtroppo non (?:posso|sono riuscit)).*(?:\r?\n|$)")


def _clean_report_text(text: str) -> str:
    return _APOLOGY_LINE.sub("", _PLACEHOLDER_URL_LINE.sub("", text))


class SynthesizerMixin:
    def _synthesize(self, project: str, goal: str, results: list[dict], role: str) -> dict:
        """The Synthesizer step: merges the temp files into <project folder>/final_report.md.

        Failed tasks (or tasks that reported ``ERRORE:``) never reach the model or the report text: the report
        only carries a one-line note ``Task N fallito: <motivo>`` for them, so errors cannot turn into invented facts.
        """
        parts, notes = [], []
        for r in results:
            if not r["ok"]:
                notes.append(f"Task {r['index']} fallito: {self._failure_reason(r)}")
                continue
            try:
                parts.append(self._tmp_file(project, r["index"]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                parts.append(r["text"])
        provider, summary, error = self._provider(role), "", ""
        run = self._new_run()
        if provider is None:
            error = f"no provider available for role '{role}'"
        elif not parts:
            error = "no completed task to summarise"
        else:
            excerpts = "\n\n---\n\n".join(p[:_SYNTH_EXCERPT_CHARS] for p in parts)
            try:
                summary = self._chat(provider, [
                    {"role": "system", "content": "You are the Synthesizer of a multi-agent swarm. Independent agents worked in "
                     "parallel on parts of one goal. Merge their partial results into ONE coherent markdown report: a short "
                     "summary first, then the findings organised (compare the items when useful), keeping source links. Use "
                     "ONLY the partial results below, which all completed successfully: never invent facts, sources or URLs "
                     "(e.g. example.com), never apologise, and never mention tool errors. Failed tasks are listed separately "
                     "by the supervisor. Reply with the report text only and do not call tools: the supervisor saves it as "
                     "final_report.md."},
                    {"role": "user", "content": f"GOAL:\n{goal}\n\nPARTIAL RESULTS:\n\n{excerpts}"
                     + ("\n\nFAILED TASKS (already noted in the report, do not describe them):\n" + "\n".join(notes) if notes else "")},
                ], run, project, role, "synthesis").strip()
            except Interrupted as exc:
                return {"interrupted": True, "error": str(exc)}
            except _agent_llm.ProviderError as exc:
                error = str(exc)
        done = len(parts)
        body = [] if not parts else [
            "## Synthesis", "",
            summary or f"(synthesis unavailable: {error or 'empty reply'}; the detailed results follow)", "",
        ]
        if notes:
            body += ["## Task falliti", "", *(f"- {n}" for n in notes), ""]
        if parts:
            body += ["## Detailed results", "", "\n\n".join(parts), ""]
        # Same filter for every outcome (1, 2 or all tasks failed): placeholder sources and apologies never ship.
        content = self._redact(_clean_report_text("\n".join([
            f"# Final report: {project}", "",
            f"- Goal: {goal}", f"- Generated: {_now()}", f"- Parallel tasks completed: {done}/{len(results)}", "",
            *body,
        ])))
        plan = self.load_plan(project)
        target = f"{plan.get('folder') or _slug(project)}/final_report.md"
        written = self.sandbox.execute("write_file", path=target, content=content, overwrite=True)
        path = written["paths"][0] if written["ok"] else ""
        step = {
            "id": 0, "role": role, "task": f"synthesizer: merge {len(results)} parallel results into final_report.md",
            "status": "done" if path else "failed", "output": summary, "error": None if path else written["error"],
            "files": {path: "created"} if path else {}, "skipped": [], "sources": {}, "finished": _now(),
        }

        def record(p: dict) -> None:
            step["id"] = len(p["steps"]) + 1
            p["steps"].append(step)
            p["queue"] = [q for q in p.get("queue", []) if not q.get("synth")]
            if path:
                p["parallel"]["final_report"] = path

        self._parallel_update(project, record)
        self._trace(project, "step", id=step["id"], role=role, status=step["status"], error=step["error"],
                    model_calls=run["model_calls"])
        return {"path": path, "error": step["error"], "synthesis_ok": bool(summary)}

    def _is_scaffold(self, path: str, folder: str) -> bool:
        return bool(folder) and path.replace("\\", "/").endswith(f"{folder}/README.md")

    def _output_present(self, rel: str, plan: dict) -> bool:
        folder = plan.get("folder", "")
        written = [p.replace("\\", "/") for s in plan["steps"] for p in (*s.get("files", {}), *s.get("skipped", []))]
        return (any(w == rel or w.endswith("/" + rel) for w in written)
                or self._file_present(rel) or (bool(folder) and self._file_present(f"{folder}/{rel}")))

    def _output_gap(self, plan: dict) -> str:
        """Why a planned write-goal produced no real output file ('' when it did). The README scaffold never counts."""
        folder = plan.get("folder", "")
        missing = [r for r in self._required_files(plan.get("goal", "")) if not self._output_present(r, plan)]
        if missing:
            return f"requested file(s) not written: {', '.join(missing)}"
        wrote = any(
            not self._is_scaffold(p, folder)
            for s in plan["steps"] for p in (*s.get("files", {}), *s.get("skipped", []))
        )
        if not wrote and not self._required_files(plan.get("goal", "")):
            return "the goal asks for a file but only the auto-generated README.md exists"
        return ""

    def _learn_procedure(self, plan: dict) -> None:
        """Procedural memory: keep the role/task sequence that worked for this kind of goal."""
        if self.memory is None:
            return
        try:
            done = [f"{s['role']}: {s['task'][:150]}" for s in plan["steps"] if s["status"] == "done"]
            if done:
                self.memory.learn_procedure(f"How to: {plan.get('goal', '')[:150]}", done, origin=f"project:{plan['project']}")
        except Exception:  # noqa: BLE001
            pass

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
        folder = plan.get("folder", "")
        outputs = [
            (r, self._output_present(r, plan)) for r in self._required_files(plan.get("goal", ""))
        ] if plan.get("enforce_output") else []
        # Only files a role really wrote are listed; the scaffold README is reported on its own line.
        files = {p: k for p, k in files.items() if not self._is_scaffold(p, folder)}
        lines = [
            f"# Report: {plan['project']}", "",
            f"- Status: **{plan['status']}**" + (f" ({plan['reason']})" if plan.get("reason") else ""),
            f"- Generated: {_now()}",
            *([f"- Folder: `{plan['folder']}`"] if plan.get("folder") else []),
            "", "## Goal", plan.get("goal", ""), "", "## Roles involved",
            *(f"- {r}" for r in roles or ["(none)"]), "", "## Files created/modified",
            *(f"- {k}: `{p}`" for p, k in files.items() or [("-", "none")]),
            "- (`README.md` of the project folder is the auto-generated scaffold, not a requested output)", "",
            *(["## Requested outputs", *(f"- `{r}`: {'present' if ok else 'MISSING'}" for r, ok in outputs), ""] if outputs else []),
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
        plan["report"] = str(path)
        try:  # the report is already safe on disk; bookkeeping must never fail the run
            self.save_plan(plan)
            _layout.update_index(self.root)
        except Exception:  # noqa: BLE001
            pass
        return str(path)
