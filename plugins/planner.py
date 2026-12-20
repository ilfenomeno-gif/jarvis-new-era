"""Planning half of the supervisor: Plan-and-Execute, team expansion and review routing (mixin of ``Supervisor``).

Shared helper module (not a tool): the plugin loader skips it.
"""

from __future__ import annotations

import re

from plugins import _agent_llm
from plugins._subagent_core import TEAMS, _URL_RE, _WRITE_GOAL_RE, _extract_json, _now, _slug

PLUGIN_HELPER = True


class PlannerMixin:
    DEFAULT_PIPELINE = ("researcher", "architect", "implementer", "reviewer")

    def _plan_steps(self, goal: str, roles: tuple[str, ...] | None = None) -> list[dict]:
        """Plan-and-Execute: ask the supervisor model for the whole step list up front.

        ``roles`` restricts the plan to one team (hierarchical sub-supervisor). Steps may also be
        ``{"team": ..., "task": ...}`` which are expanded into their own sub-plan when reached.
        """
        allowed = tuple(r for r in (roles or tuple(self.roles)) if r in self.roles)
        teams = {} if roles else {n: tuple(r for r in rs if r in self.roles) for n, rs in TEAMS.items()}
        teams = {n: rs for n, rs in teams.items() if rs}
        provider = self._provider("supervisor")
        steps: list[dict] = []
        if provider is not None:
            team_hint = (
                " For a large independent chunk you may delegate to a team instead: "
                '{"team":"<team>","task":"<task>"}. Teams: ' + ", ".join(f"{n} ({', '.join(rs)})" for n, rs in teams.items()) + "."
                if teams else ""
            )
            try:
                reply = provider.chat([
                    {"role": "system", "content": "Split the goal into 2-8 ordered steps. Include only the roles the goal "
                     "really needs (skip research for well-known tasks, skip the architect for trivial ones). "
                     "If the goal asks to write/save/create a file the implementer step is mandatory. If it asks to read the "
                     "browser, the active page or Chrome, give that step to the researcher (it uses chrome_reader.read_active_page, not web search). "
                     'Reply ONLY with JSON '
                     '{"steps":[{"role":"<role>","task":"<task>"}]}. Roles: ' + ", ".join(sorted(allowed)) + "." + team_hint},
                    {"role": "user", "content": goal},
                ])
                self._count_call()
                data = _extract_json(reply) or {}
                for item in data.get("steps", []):
                    if not isinstance(item, dict) or not str(item.get("task", "")).strip():
                        continue
                    if item.get("role") in allowed:
                        steps.append({"role": item["role"], "task": str(item["task"])[:500]})
                    elif item.get("team") in teams:
                        steps.append({"team": item["team"], "task": str(item["task"])[:500]})
            except _agent_llm.ProviderError:
                steps = []
        if steps:
            return self._ensure_implementer(goal, steps, allowed)
        fallback = roles if roles else self.DEFAULT_PIPELINE
        return [{"role": r, "task": f"{r} step for: {goal}"} for r in fallback if r in self.roles]

    @staticmethod
    def goal_requires_output(goal: str) -> bool:
        return bool(_WRITE_GOAL_RE.search(_URL_RE.sub(" ", str(goal or ""))))

    def _ensure_implementer(self, goal: str, steps: list[dict], allowed: tuple[str, ...]) -> list[dict]:
        """A goal that asks to write/save a file always gets an implementer step; the planner cannot skip it."""
        if "implementer" not in allowed or not self.goal_requires_output(goal):
            return steps
        if any(s.get("role") == "implementer" for s in steps):
            return steps
        if any("implementer" in TEAMS.get(s.get("team"), ()) for s in steps):
            return steps  # enforced again when that team step is expanded
        position = next((i for i, s in enumerate(steps) if s.get("role") == "reviewer"), len(steps))
        steps.insert(position, {
            "role": "implementer",
            "task": ("Write the file(s) the goal asks for with fs_sandbox.write_file, using the findings of the previous "
                     f"steps. Goal: {goal}")[:500],
        })
        return steps

    def start(self, goal: str, project: str, steps: list[dict] | None = None,
              max_steps: int = 12, max_model_calls: int = 60, kind: str | None = None) -> dict:
        """Create (or restart) a plan queue for ``goal`` and run it.

        ``kind`` ('code' | 'research') picks the folder layout; by default it is detected from the goal.
        """
        project = _slug(project)
        self._calls_total = 0
        plan = self.load_plan(project)
        plan.update(goal=str(goal)[:1000], status="running", steps=[], queue=[], revisions=0, started=_now())
        # Only a supervisor-made plan is held to the "file really written" check; explicit steps are the caller's choice.
        plan["enforce_output"] = not steps and self.goal_requires_output(goal)
        plan["queue"] = [s for s in (steps or self._plan_steps(goal)) if s.get("role") in self.roles or s.get("team") in TEAMS]
        plan["model_calls"] = self._calls_total
        queued = [s.get("role") or f"team:{s.get('team')}" for s in plan["queue"]]
        self._assign_folder(plan, str(goal), queued, kind, legacy_ok=False)
        self.save_plan(plan)
        return self._execute(project, max_steps, max_model_calls)

    def resume(self, project: str, max_steps: int = 12, max_model_calls: int = 60) -> dict:
        """Continue from the checkpoint: finished steps are kept, the queue is replayed."""
        project = _slug(project)
        plan = self.load_plan(project)
        if plan.get("status") == "new":
            return {"ok": False, "error": f"no plan for project '{project}'"}
        if plan.get("mode") == "parallel":
            return self.resume_parallel(project, max_model_calls=max_model_calls)
        self._calls_total = int(plan.get("model_calls", 0))
        return self._execute(project, max_steps, max_model_calls)

    @staticmethod
    def _parse_verdict(output: str) -> str:
        """Reviewer verdict: 'approve', 'approve-with-changes', 'reject' or '' when absent."""
        match = re.search(r"##\s*Verdict\s*\n+(.*)", output, re.IGNORECASE)
        text = (match.group(1) if match else "").lower()
        for verdict in ("approve-with-changes", "reject", "approve"):
            if verdict in text:
                return verdict
        return ""

    def _expand_team(self, project: str, plan: dict) -> bool:
        """Hierarchical delegation: a team step becomes the sub-plan of that team's sub-supervisor."""
        item = plan["queue"][0]
        team = tuple(r for r in TEAMS.get(item.get("team"), ()) if r in self.roles)
        sub = self._plan_steps(item["task"], roles=team) if team else []
        sub = self._ensure_implementer(plan.get("goal", ""), sub, team) if sub else sub
        plan["queue"][0:1] = [dict(s, team=item["team"]) for s in sub]
        self._trace(project, "route", decision="expand_team", team=item.get("team"), steps=len(sub))
        return bool(sub)

    def _route_after_review(self, project: str, plan: dict, step: dict) -> str | None:
        """Conditional routing: a rejected review sends the work back to the implementer, then re-reviews."""
        verdict = self._parse_verdict(step.get("output", ""))
        if verdict != "reject":
            return None
        if "implementer" in self.roles and plan.get("revisions", 0) < self.max_revisions:
            plan["revisions"] = plan.get("revisions", 0) + 1
            plan["queue"][:0] = [
                {"role": "implementer", "task": "Fix every issue raised in the reviewer's last report, then summarise the changes."},
                {"role": "reviewer", "task": "Re-review the fixed files and give a new verdict."},
            ]
            self._trace(project, "route", decision="revise_after_reject", revision=plan["revisions"])
            return None
        return f"reviewer rejected the work after {plan.get('revisions', 0)} revision(s)"
