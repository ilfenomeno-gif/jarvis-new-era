"""Save an idea locally after explicit consent."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    idea = _idea_common.get_idea_store().save(
        values.get("text"),
        category=values.get("category"),
    )
    return _idea_common.encode({
        "ok": True,
        "id": idea["id"],
        "category": idea["category"],
    })


TOOL = {
    "name": "idea_save",
    "description": (
        "Salva localmente un'idea. Richiede JARVIS_IDEA_INCUBATOR=1 e "
        "consenso esplicito (consent=true); non cercare informazioni esterne."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING", "description": "Testo dell'idea, massimo 2000 caratteri."},
            "category": {"type": "STRING", "description": "Categoria facoltativa."},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito dell'utente."},
        },
        "required": ["text", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
