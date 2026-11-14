"""Opt-in click on one uniquely identified control in an allowlisted window."""
import json
import os

from core.gui_observer import GUIObserver

FEATURE_FLAG = "JARVIS_GUI_AUTOMATION"


def run(parameters=None, **_context) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return json.dumps(
            {
                "ok": False,
                "error": "disabled",
                "message": "Automazione GUI disabilitata.",
            },
            ensure_ascii=False,
        )
    values = parameters or {}
    window_title = values.get("window_title")
    element_description = values.get("element_description")
    dry_run = values.get("dry_run", False)
    if not isinstance(window_title, str) or not window_title.strip():
        raise ValueError("window_title è obbligatorio.")
    if not isinstance(element_description, str) or not element_description.strip():
        raise ValueError("element_description è obbligatorio.")
    if not isinstance(dry_run, bool):
        raise ValueError("dry_run deve essere booleano.")

    result = GUIObserver(window_title=window_title).verify_click(
        element_description,
        dry_run=dry_run,
    )
    if not result["ok"]:
        return str(result["message"])
    if dry_run:
        return (
            f"Dry run: elemento {result['target']!r} verificato in "
            f"{result['window_title']!r}; nessun click eseguito."
        )
    return json.dumps(result, ensure_ascii=False)


TOOL = {
    "name": "gui_click",
    "description": (
        "Verifica e, previa autorizzazione, clicca un controllo univoco "
        "in una finestra GUI autorizzata."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "window_title": {"type": "STRING"},
            "element_description": {"type": "STRING"},
            "dry_run": {"type": "BOOLEAN", "default": False},
        },
        "required": ["window_title", "element_description"],
    },
    "risk_class": "write",
    "handler": run,
}
