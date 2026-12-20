"""Resilience half of the supervisor: tool fallback chains and self-healing of missing API keys (mixin of
``Supervisor``).

Shared helper module (not a tool): the plugin loader skips it.

- ``TOOL_FALLBACKS`` says, for each critical tool, which tools to try next when it fails. When the whole chain
  fails the sub-agent is told to answer from its own knowledge and the answer is marked ``FONTE NON VERIFICATA``.
- A tool error like ``not configured: set TAVILY_API_KEY`` first triggers a key lookup (``~/.jarvis/env``, the
  project ``.env``, the process environment). If the key is found the tool is retried; otherwise the user is
  asked for it (voice) and the plan records ``needs_config``.
"""

from __future__ import annotations

from dataclasses import replace

from core import env_secrets
from plugins._subagent_core import _URL_RE

PLUGIN_HELPER = True

# tool -> tools tried next, in order. An empty chain still gets the "unverified knowledge" last resort.
TOOL_FALLBACKS: dict[str, tuple[str, ...]] = {
    "chrome_reader.read_active_page": ("web_research.fetch", "web_research.search"),
    "web_research.fetch": ("web_research.search",),
    "web_research.search": (),
}
UNVERIFIED_NOTE = "FONTE NON VERIFICATA"
_NO_FALLBACK_ERRORS = ("Chrome usage is banned in this task",)


class ResilienceMixin:
    def _exec_tool(self, role, name: str, args: dict, project: str, run: dict) -> dict:
        """Run a tool; on failure heal a missing key, then walk ``TOOL_FALLBACKS[name]``."""
        result = self._exec_tool_once(role, name, args, project, run)
        if result.get("ok") or name not in role.tools or not isinstance(args, dict):
            return result
        if result.get("error") in _NO_FALLBACK_ERRORS:
            return result
        if self._heal_missing_key(result, project):
            result = self._exec_tool_once(role, name, args, project, run)
            if result.get("ok"):
                return result
        chain = TOOL_FALLBACKS.get(name)
        if chain is None:
            return result
        errors = [f"{name}: {str(result.get('error'))[:120]}"]
        for fallback in chain:
            fb_args = self._fallback_args(fallback, args, run)
            if fb_args is None:
                errors.append(f"{fallback}: skipped (nothing to look up)")
                continue
            self._trace(project, "tool_fallback", role=role.name, tool=name, fallback=fallback)
            fb_role = role if fallback in role.tools else replace(role, tools=(*role.tools, fallback))
            alt = self._exec_tool_once(fb_role, fallback, fb_args, project, run)
            if not alt.get("ok") and self._heal_missing_key(alt, project):
                alt = self._exec_tool_once(fb_role, fallback, fb_args, project, run)
            if alt.get("ok"):
                return {**alt, "fallback_for": name, "via": fallback}
            errors.append(f"{fallback}: {str(alt.get('error'))[:120]}")
        run["unverified"] = True
        return {
            "ok": False, "unverified": True, "error": "; ".join(errors),
            "hint": (f"Every source failed. Answer from your own knowledge and start the answer with "
                     f"'{UNVERIFIED_NOTE}' so the reader knows nothing was verified."),
        }

    @staticmethod
    def _fallback_args(tool: str, args: dict, run: dict) -> dict | None:
        task = str(run.get("task") or "")
        if tool == "web_research.fetch":
            url = args.get("url")
            if not (isinstance(url, str) and url.startswith(("http://", "https://"))):
                found = _URL_RE.findall(task)
                url = found[0] if found else None
            return {"url": url} if url else None
        if tool == "web_research.search":
            query = args.get("query") or args.get("url") or task[:200]
            return {"query": str(query).strip()[:300]} if str(query).strip() else None
        return dict(args)

    @staticmethod
    def _mark_unverified(reply: str, run: dict) -> str:
        if run.get("unverified") and UNVERIFIED_NOTE not in reply:
            return f"**{UNVERIFIED_NOTE}** (nessuna fonte raggiungibile: risposta dalla conoscenza interna)\n\n{reply}"
        return reply

    # -- self-healing of missing configuration ----------------------------------------------
    def _heal_missing_key(self, result: dict, project: str) -> bool:
        """True when the key a tool complained about was found (and exported), so the call can be retried."""
        key = env_secrets.missing_key_in(result.get("error", ""))
        if not key:
            return False
        source = env_secrets.resolve_key(key)
        if source:
            self._trace(project, "config_healed", key=key, source=source)
            return True
        self._request_key(key, project)
        return False

    def _request_key(self, key: str, project: str) -> None:
        asked = self._asked_keys
        with self._lock:
            if key in asked:
                return
            asked.add(key)
        message = env_secrets.ask_for_key_message(key)
        self._trace(project, "config_missing", key=key, question=message)
        try:
            with self._plan_lock:
                plan = self.load_plan(project)
                needs = plan.setdefault("needs_config", [])
                if key not in needs:
                    needs.append(key)
                self.save_plan(plan)
        except (OSError, ValueError):
            pass
        callback = self.on_missing_key
        if callable(callback):
            try:
                callback(key, message)
            except Exception:  # noqa: BLE001 - asking is best effort, never a failure source
                pass
