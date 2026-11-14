"""Read safe UI Automation control labels from one allowlisted window."""
import json
import os

from core.gui_observer import GUIObserver

FEATURE_FLAG = "JARVIS_ACCESSIBILITY_ASSISTANT"


def run(parameters=None, **_context) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return json.dumps({
            "ok": False,
            "error": "disabled",
            "message": "Assistente di accessibilità GUI disabilitato.",
        }, ensure_ascii=False)
    values = parameters or {}
    window_title = values.get("window_title")
    if not isinstance(window_title, str) or not window_title.strip():
        raise ValueError("window_title è obbligatorio.")
    if values.get("consent") is not True:
        return json.dumps({
            "ok": False,
            "error": "explicit_consent_required",
        }, ensure_ascii=False)
    return json.dumps(
        GUIObserver(window_title=window_title).read_accessible_controls(),
        ensure_ascii=False,
    )


TOOL = {
    "name": "gui_accessibility_read",
    "description": (
        "Legge i nomi dei controlli interattivi visibili in una finestra "
        "autorizzata. Richiede consenso; non cattura immagini, non digita e "
        "redige le etichette sensibili."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "window_title": {"type": "STRING"},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["window_title", "consent"],
    },
    "risk_class": "read",
    "handler": run,
}
