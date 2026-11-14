"""Remove one document or an entire authorized folder from the local RAG index."""
import json
import os

from core.local_rag import LocalRAG

FEATURE_FLAG = "JARVIS_LOCAL_RAG"


def run(parameters=None, **_context) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return json.dumps({"ok": False, "error": "disabled"}, ensure_ascii=False)
    values = parameters or {}
    if values.get("consent") is not True:
        return json.dumps(
            {"ok": False, "error": "explicit_consent_required"},
            ensure_ascii=False,
        )
    result = LocalRAG().remove(
        values.get("root_id"),
        relative_path=values.get("relative_path"),
    )
    return json.dumps(result, ensure_ascii=False)


TOOL = {
    "name": "local_rag_remove",
    "description": (
        "Rimuove dall'indice locale un documento autorizzato o tutti i documenti "
        "di una radice RAG. Non cancella i file sorgente e richiede consenso."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "root_id": {"type": "STRING"},
            "relative_path": {"type": "STRING"},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["root_id", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
