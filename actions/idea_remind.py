"""Set a reminder for a locally stored idea."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    remind_at = _idea_common.parse_reminder_when(values.get("when"))
    store = _idea_common.get_idea_store()
    if store.get(values.get("idea_id")) is None:
        return _idea_common.encode({"ok": False, "error": "not_found"})
    idea = store.update(values.get("idea_id"), remind_at=remind_at)
    return _idea_common.encode({
        "ok": True,
        "id": idea["id"],
        "remind_at": idea["remind_at"],
    })


TOOL = {
    "name": "idea_remind",
    "description": (
        "Imposta un promemoria locale per un'idea. when accetta '3d', "
        "'tomorrow' o una data ISO8601. Richiede consent=true."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "idea_id": {"type": "STRING"},
            "when": {"type": "STRING"},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito dell'utente."},
        },
        "required": ["idea_id", "when", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
