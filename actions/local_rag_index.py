"""Explicitly index one allowlisted folder into the private local RAG database."""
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
    result = LocalRAG().index_root(values.get("root_id"))
    return json.dumps(result, ensure_ascii=False)


TOOL = {
    "name": "local_rag_index",
    "description": (
        "Indicizza localmente documenti di testo in una cartella configurata "
        "nella allowlist RAG. Non legge percorsi scelti dal modello e non invia "
        "documenti a servizi esterni; richiede consenso esplicito."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "root_id": {"type": "STRING"},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["root_id", "consent"],
    },
    "risk_class": "write",
    "handler": run,
}
