"""Optionally search public web sources related to an idea."""
from actions import _idea_common

FEATURE_FLAG = _idea_common.FEATURE_FLAG


def run(parameters=None) -> str:
    values = parameters if isinstance(parameters, dict) else {}
    rejection = _idea_common.gate(values)
    if rejection:
        return _idea_common.encode(rejection)
    idea = _idea_common.get_idea_store().get(values.get("idea_id"))
    if idea is None:
        return _idea_common.encode({"ok": False, "error": "not_found"})

    from actions.web_search import _ddg_search, _run_bounded

    query = " ".join((idea["text"], idea["category"])).strip()
    results = _run_bounded(
        lambda: _ddg_search(query, max_results=5, redact_errors=True),
        timeout=5.0,
        label="idea research",
    )
    if results is None:
        return _idea_common.encode({
            "ok": False,
            "error": "provider_timeout",
        })
    sources = []
    if isinstance(results, list):
        for result in results:
            source = _idea_common.source_record(result)
            if source is not None:
                sources.append(source)
            if len(sources) == 5:
                break
    return _idea_common.encode({"ok": True, "sources": sources})


TOOL = {
    "name": "idea_research",
    "description": (
        "Cerca fonti web pubbliche correlate a un'idea e restituisce titoli e URL. "
        "Invia il testo dell'idea al provider esterno solo con consent=true; "
        "non salva i risultati."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "idea_id": {"type": "STRING"},
            "consent": {"type": "BOOLEAN", "description": "Consenso esplicito all'invio esterno."},
        },
        "required": ["idea_id", "consent"],
    },
    "risk_class": "read",
    "handler": run,
}
