"""Delete a locally stored idea after explicit consent."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    deleted = _idea_common.get_idea_store().delete(values.get("idea_id"))
    return _idea_common.encode(
        {"ok": True} if deleted else {"ok": False, "error": "not_found"}
    )


TOOL = {
    "name": "idea_delete",
    "description": "Elimina un'idea locale; richiede consent=true.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "idea_id": {"type": "STRING"},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito dell'utente."},
        },
        "required": ["idea_id", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
