"""Multimodal closed-loop Vision + UIA desktop operator (See -> Plan -> Act -> Verify)."""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core import computer_use
from core.human_computer_skills import (
    SUPPORTED_HUMAN_ACTIONS,
    SkillResult,
    capture_observation,
    execute_human_action,
)
from core.unified_computer_loop import StepResult

_log = logging.getLogger("jarvis.human_agent")
_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL | re.IGNORECASE)


def parse_action_plan(raw_text: str) -> dict[str, Any]:
    """Extract a structured action dict from model output, handling fenced markdown JSON."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Empty planner response")
    match = _JSON_FENCE_RE.search(text)
    candidate = match.group(1) if match else text
    if not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            candidate = candidate[start : end + 1]
    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise TypeError("Planner JSON must be an object")
    action = str(parsed.get("action") or "").strip().casefold()
    if not action:
        raise ValueError("Planner JSON missing 'action'")
    args = parsed.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise TypeError("Planner 'args' must be a JSON object")
    return {
        "thought": str(parsed.get("thought") or ""),
        "action": action,
        "args": args,
        "done_summary": str(parsed.get("done_summary") or ""),
    }


def _build_planner_prompt(
    goal: str,
    observation: dict[str, Any],
    history: list[dict[str, Any]],
    stall_hint: str = "",
) -> str:
    w = observation.get("screen_width", 1920)
    h = observation.get("screen_height", 1080)
    fg_proc = observation.get("foreground_process", "")
    fg_title = observation.get("window_title", "")
    uia_tree = str(observation.get("uia_tree") or "")[:2500]
    wins = observation.get("windows") or []
    recent = [
        {
            "step": item.get("step"),
            "backend": item.get("backend"),
            "output": str(item.get("output") or "")[:160],
            "error": str(item.get("error") or "")[:120],
        }
        for item in history[-6:]
    ]
    actions_list = sorted(SUPPORTED_HUMAN_ACTIONS | {"done"})
    return (
        "Sei l'operatore desktop autonomo di JARVIS con le stesse capacità operative di un utente umano su Windows.\n"
        f"OBIETTIVO UTENTE: {goal}\n"
        f"RISOLUZIONE SCHERMO: {w}x{h} (usa coordinate NORMALIZZATE 0..1000 rispetto all'intero schermo!).\n"
        f"FINESTRA ATTIVA: processo={fg_proc!r}, titolo={fg_title!r}\n"
        + (f"FINESTRE APERTE: {json.dumps(wins, ensure_ascii=False)}\n" if wins else "")
        + (f"ALBERO UIA (cua-driver):\n{uia_tree}\n" if uia_tree else "")
        + (f"ULTIMI PASSI: {json.dumps(recent, ensure_ascii=False)}\n" if recent else "")
        + (f"NOTA STALLO: {stall_hint}\n" if stall_hint else "")
        + "\nAzioni valide:\n"
        f"{', '.join(actions_list)}\n\n"
        "Dettaglio args:\n"
        '- click / double_click / right_click / move: {"x": 0..1000, "y": 0..1000}\n'
        '- drag: {"x1": 0..1000, "y1": 0..1000, "x2": 0..1000, "y2": 0..1000}\n'
        '- scroll: {"direction": "up"|"down"|"left"|"right", "amount": 3, "x": 500, "y": 500}\n'
        '- type_text: {"text": "...", "enter": true|false}\n'
        '- press_key: {"key": "enter"|"tab"|"escape"|"win"|...}\n'
        '- hotkey: {"keys": ["ctrl", "s"]}\n'
        '- cua_click / cua_type: {"element_index": 0, "pid": 123, "text": "..."}\n'
        '- open_app: {"name": "notepad"|"chrome"|...}\n'
        '- focus_window: {"title": "..."|"app": "..."}\n'
        '- open_url: {"url": "https://..."}\n'
        '- clipboard_read / clipboard_write: {"text": "..."}\n'
        '- run_shell: {"command": "PowerShell command"} (solo in modalità Unrestricted)\n'
        '- wait: {"seconds": 1.0}\n'
        '- done: {"done_summary": "spiegazione sintetica di cosa hai completato e verificato sullo schermo"}\n\n'
        "Rispondi ESCLUSIVAMENTE con un oggetto JSON valido della forma:\n"
        '{"thought": "...", "action": "<nome_azione>", "args": {...}, "done_summary": "..."}'
    )


def _gemini_vision_plan(
    goal: str,
    observation: dict[str, Any],
    history: list[dict[str, Any]],
    stall_hint: str = "",
    *,
    models: tuple[str, ...] = _DEFAULT_MODELS,
) -> dict[str, Any]:
    from google import genai
    from google.genai import types as gtypes

    from core.api_keys import gemini_api_key

    api_key = gemini_api_key(_ROOT / "config")
    if not api_key:
        raise RuntimeError("Gemini API key is missing for HumanComputerAgent")

    client = genai.Client(api_key=api_key)
    prompt = _build_planner_prompt(goal, observation, history, stall_hint)
    parts: list[Any] = []
    image_bytes = observation.get("image_bytes")
    if isinstance(image_bytes, (bytes, bytearray)) and image_bytes:
        parts.append(
            gtypes.Part.from_bytes(
                data=bytes(image_bytes),
                mime_type=str(observation.get("mime_type") or "image/jpeg"),
            )
        )
    parts.append(prompt)

    last_exc: Exception | None = None
    for model_name in models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=parts,
            )
            return parse_action_plan(response.text or "")
        except Exception as exc:
            last_exc = exc
            _log.debug("Planner model %s failed: %s", model_name, exc)
    raise RuntimeError(f"Vision planner failed across {list(models)}: {last_exc}") from last_exc


class HumanComputerAgent:
    """Callable step executor for UnifiedComputerLoop: observe screen -> plan -> act -> verify."""

    def __init__(
        self,
        *,
        planner: Callable[[str, dict[str, Any], list[dict[str, Any]], str], dict[str, Any]] | None = None,
        observer: Callable[..., dict[str, Any]] | None = None,
        executor: Callable[..., SkillResult] | None = None,
        models: tuple[str, ...] = _DEFAULT_MODELS,
        verify_pause_s: float = 0.25,
    ) -> None:
        self._custom_observer = observer is not None
        self._observer = observer or capture_observation
        self._executor = executor or execute_human_action
        self._models = models
        self._verify_pause_s = max(0.0, float(verify_pause_s))
        self._planner = planner or (
            lambda goal, obs, hist, hint: _gemini_vision_plan(goal, obs, hist, hint, models=self._models)
        )

    def __call__(
        self,
        step_index: int,
        backend: str,
        goal: str,
        context: dict[str, Any],
    ) -> StepResult:
        if computer_use.emergency_stop_triggered():
            return StepResult(done=False, state_hash="", output="", error="stopped_by_user")
        target_app = str(context.get("target_app") or "")
        history = list(context.get("history") or [])
        include_uia = backend != "vision_input"

        obs = self._observer(target_app=target_app, include_uia=include_uia)
        obs_hash = str(obs.get("state_hash") or obs.get("perceptual_hash") or "")
        app_label = str(obs.get("foreground_process") or obs.get("target_app") or target_app)

        stall_hint = ""
        if len(history) >= 2 and all(h.get("state_hash") == obs_hash for h in history[-2:] if h.get("state_hash")):
            stall_hint = (
                "ATTENZIONE: gli ultimi 2 passi non hanno cambiato lo schermo. "
                "Prova un'azione alternativa (es. focus_window, scorciatoia da tastiera, click su coordinate diverse o scroll)."
            )

        try:
            plan = self._planner(goal, obs, history, stall_hint)
        except Exception as exc:
            return StepResult(
                done=False,
                state_hash=obs_hash,
                output="",
                error=f"planner_error: {exc}",
                uia_rich=obs.get("uia_rich"),
                app_name=app_label,
            )

        action = str(plan.get("action") or "").strip().casefold()
        args = dict(plan.get("args") or {})
        thought = str(plan.get("thought") or "").strip()

        if action == "done":
            summary = str(plan.get("done_summary") or thought or "Obiettivo completato.")
            return StepResult(
                done=True,
                state_hash=obs_hash,
                output=summary,
                uia_rich=obs.get("uia_rich"),
                app_name=app_label,
            )

        sw = int(obs.get("screen_width") or 1920)
        sh = int(obs.get("screen_height") or 1080)
        skill_res = self._executor(action, args, screen_size=(sw, sh), normalized=True)

        post_hash = obs_hash
        if not self._custom_observer and self._verify_pause_s > 0.0:
            time.sleep(self._verify_pause_s)
            try:
                post_obs = self._observer(target_app=target_app, include_uia=False)
                post_hash = str(post_obs.get("state_hash") or post_obs.get("perceptual_hash") or obs_hash)
                if post_obs.get("foreground_process"):
                    app_label = str(post_obs["foreground_process"])
            except Exception:
                pass

        return StepResult(
            done=False,
            state_hash=post_hash,
            output=f"[{action}] {skill_res.output or thought}".strip(),
            error=skill_res.error,
            uia_rich=obs.get("uia_rich"),
            app_name=app_label,
        )
