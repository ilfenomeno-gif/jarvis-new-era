"""Search local RAG and display retrieved text only in the private local HUD."""
import json
import os

from core.local_rag import LocalRAG

FEATURE_FLAG = "JARVIS_LOCAL_RAG"


def run(parameters=None, *, show_private_local=None, **_context) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return json.dumps({"ok": False, "error": "disabled"}, ensure_ascii=False)
    values = parameters or {}
    if values.get("consent") is not True:
        return json.dumps(
            {"ok": False, "error": "explicit_consent_required"},
            ensure_ascii=False,
        )
    if not callable(show_private_local):
        raise RuntimeError(
            "La visualizzazione privata locale non è disponibile; ricerca non eseguita."
        )
    results = LocalRAG().search(
        values.get("query"),
        root_id=values.get("root_id"),
        limit=values.get("limit", 5),
    )
    if results:
        display = "Risultati RAG locale:\n\n" + "\n\n".join(
            f"{item['root_id']}:{item['relative_path']}:"
            f"{item['start_line']}-{item['end_line']}\n{item['excerpt']}"
            for item in results
        )
    else:
        display = "Nessun risultato nell'indice locale autorizzato."
    show_private_local(display)
    return json.dumps({
        "ok": True,
        "result_count": len(results),
        "displayed_locally": True,
        "message": "Risultati e citazioni mostrati solo nella HUD locale.",
    }, ensure_ascii=False)


TOOL = {
    "name": "local_rag_search",
    "description": (
        "Cerca nell'indice SQLite FTS5 locale autorizzato. Estratti e citazioni "
        "sono mostrati solo nella HUD privata locale e non restituiti al modello "
        "o a servizi cloud. Richiede consenso esplicito."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING"},
            "root_id": {"type": "STRING"},
            "limit": {"type": "INTEGER", "default": 5},
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["query", "consent"],
    },
    "risk_class": "read",
    "handler": run,
}
