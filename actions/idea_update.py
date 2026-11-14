"""Edit an idea's text, category, status, or reminder date."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG
_EDITABLE_FIELDS = frozenset({"text", "category", "status", "remind_at"})


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    unknown = set(values) - _EDITABLE_FIELDS - {"idea_id", "consent"}
    if unknown:
        raise ValueError("Campi di aggiornamento non consentiti.")
    fields = {key: values[key] for key in _EDITABLE_FIELDS if key in values}
    if not fields:
        raise ValueError("Specificare almeno un campo da aggiornare.")
    store = _idea_common.get_idea_store()
    if store.get(values.get("idea_id")) is None:
        return _idea_common.encode({"ok": False, "error": "not_found"})
    idea = store.update(values.get("idea_id"), **fields)
    return _idea_common.encode({
        "ok": True,
        "id": idea["id"],
        "category": idea["category"],
        "status": idea["status"],
    })


TOOL = {
    "name": "idea_update",
    "description": (
        "Modifica un'idea salvata. Richiede almeno uno tra text, category, "
        "status e remind_at, oltre a consent=true."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "idea_id": {"type": "STRING"},
            "text": {"type": "STRING", "description": "Nuovo testo, massimo 2000 caratteri."},
            "category": {"type": "STRING"},
            "status": {"type": "STRING", "enum": ["active", "archived", "done"]},
            "remind_at": {"type": "STRING", "description": "Nuova data ISO8601; omettere per non modificarla."},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito dell'utente."},
        },
        "required": ["idea_id", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
