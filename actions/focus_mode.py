"""Opt-in pause for Jarvis proactive notifications and voice."""
import json
import os

FEATURE_FLAG = "JARVIS_FOCUS_MODE"


def run(parameters=None, *, focus_mode_controller=None, **_context) -> str:
    values = parameters or {}
    mode = values.get("mode")
    if not isinstance(mode, str) or mode not in {"on", "off"}:
        raise ValueError("mode deve essere on oppure off.")
    if mode == "on":
        if os.environ.get(FEATURE_FLAG) != "1":
            return json.dumps({"ok": False, "error": "disabled"}, ensure_ascii=False)
        if values.get("consent") is not True:
            return json.dumps(
                {"ok": False, "error": "explicit_consent_required"},
                ensure_ascii=False,
            )
        if focus_mode_controller is None:
            raise RuntimeError("Il controller Focus Mode non è disponibile.")
        result = focus_mode_controller.activate(consent=True)
    else:
        if focus_mode_controller is None:
            raise RuntimeError("Il controller Focus Mode non è disponibile.")
        result = focus_mode_controller.deactivate()
    return json.dumps(result, ensure_ascii=False)


TOOL = {
    "name": "focus_mode",
    "description": (
        "Attiva in modo reversibile la pausa degli avvisi proattivi e della voce "
        "di Jarvis. Non cambia notifiche del sistema operativo, microfono o "
        "promemoria espliciti. L'attivazione richiede JARVIS_FOCUS_MODE=1 e "
        "consent=true; la disattivazione ripristina la pausa preesistente."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "enum": ["on", "off"]},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["mode"],
    },
    "risk_class": "write",
    "handler": run,
}
