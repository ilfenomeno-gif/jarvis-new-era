"""Opt-in recorder and replay for verified UI Automation click sequences."""
from __future__ import annotations

import json
import os

from core import computer_use
from core.gui_observer import GUIObserver
from core.gui_workflows import get_default_recorder

FEATURE_FLAG = "JARVIS_GUI_WORKFLOWS"
_GUI_FLAG = "JARVIS_GUI_AUTOMATION"


def run(parameters=None, cancel_signal=None) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return _json({
            "ok": False,
            "error": "disabled",
            "message": "Registrazione workflow GUI disabilitata.",
        })
    if os.environ.get(_GUI_FLAG) != "1":
        return _json({
            "ok": False,
            "error": "gui_automation_disabled",
            "message": "Abilitare prima JARVIS_GUI_AUTOMATION.",
        })

    values = parameters or {}
    action = values.get("action")
    recorder = get_default_recorder()
    if action == "start":
        window_title = values.get("window_title")
        consent = values.get("consent", False)
        if not isinstance(window_title, str) or not window_title.strip():
            raise ValueError("window_title è obbligatorio per avviare la registrazione.")
        if not isinstance(consent, bool):
            raise ValueError("consent deve essere booleano.")
        window = GUIObserver(window_title=window_title).validate_active_window()
        result = recorder.start(
            values.get("name"),
            window["window_title"],
            window["process"],
            consent=consent,
        )
        return _json({"ok": True, **result})
    if action == "status":
        return _json({"ok": True, **recorder.status()})
    if action == "stop":
        return _json({"ok": True, **recorder.stop()})
    if action == "review":
        return _json({"ok": True, **recorder.review(values.get("name"))})
    if action == "save":
        return _json({"ok": True, **recorder.save(values.get("name"))})
    if action == "list":
        return _json({"ok": True, "workflows": recorder.list_saved()})
    if action == "delete":
        deleted = recorder.delete(values.get("name"))
        return _json({"ok": deleted, "deleted": deleted})
    if action == "replay":
        workflow = recorder.get_saved(values.get("name"))
        return _replay(workflow, cancel_signal)
    raise ValueError("action deve essere start, status, stop, review, save, list, delete o replay.")


def _replay(workflow: dict, cancel_signal) -> str:
    completed = 0
    for step in workflow["steps"]:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        if computer_use.emergency_stop_triggered():
            return _json({
                "ok": False,
                "error": "stopped",
                "completed": completed,
                "message": "Replay interrotto dal pulsante di emergenza.",
            })
        observer = GUIObserver(
            window_title=workflow["window_title"],
            expected_process=workflow["process"],
        )
        result = observer.verify_click(step["target"])
        if not result["ok"] or not result["clicked"]:
            return _json({
                "ok": False,
                "error": "replay_paused",
                "completed": completed,
                "failed_target": step["target"],
                "message": str(result.get("message", "Passo non verificato.")),
            })
        completed += 1
    return _json({
        "ok": True,
        "completed": completed,
        "workflow": workflow["name"],
    })


def _json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)


TOOL = {
    "name": "gui_workflow",
    "description": (
        "Registra con consenso, esamina, salva e riproduce sequenze di click "
        "semantici verificati in una sola finestra GUI autorizzata. Non registra "
        "testo digitato o coordinate; i campi sensibili sono esclusi."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "start, status, stop, review, save, list, delete o replay.",
            },
            "name": {"type": "STRING"},
            "window_title": {"type": "STRING"},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": run,
}
