"""List locally stored ideas after explicit consent."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG
_STATUSES = ["active", "archived", "done"]


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    status = values.get("status", "active")
    limit = values.get("limit", 20)
    if not isinstance(status, str) or status not in _STATUSES:
        raise ValueError("status deve essere active, archived o done.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit deve essere un intero tra 1 e 100.")
    ideas = _idea_common.get_idea_store().list(status=status)
    return _idea_common.encode([
        {
            "id": idea["id"],
            "text": idea["text"],
            "category": idea["category"],
            "created_at": idea["created_at"],
            "remind_at": idea["remind_at"],
        }
        for idea in ideas[:limit]
    ])


TOOL = {
    "name": "idea_list",
    "description": (
        "Elenca le idee locali per stato. Richiede JARVIS_IDEA_INCUBATOR=1 "
        "e consent=true; restituisce solo un riepilogo compatto."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "status": {"type": "STRING", "enum": _STATUSES, "default": "active"},
            "limit": {"type": "INTEGER", "default": 20},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito dell'utente."},
        },
        "required": ["consent"],
    },
    "risk_class": "read",
    "handler": run,
}
