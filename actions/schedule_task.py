"""Schedule safe spoken reminders, weather reports, and briefings."""
from __future__ import annotations

import os

from core.scheduler import get_scheduler

_DAILY_BRIEFING_FLAG = "JARVIS_DAILY_BRIEFING"


def schedule_task(parameters: dict | None = None, **_context) -> str:
    values = parameters or {}
    kind = values.get("kind", "reminder")
    consented = values.get("consent") is True
    sources = values.get("sources")
    if kind == "briefing":
        if os.environ.get(_DAILY_BRIEFING_FLAG) != "1":
            raise RuntimeError("Il briefing giornaliero è disabilitato.")
        if not consented:
            raise ValueError("Pianificare un briefing richiede consenso esplicito.")
    task = get_scheduler().add(
        kind, values.get("message", ""),
        values.get("schedule", "once"), delay_minutes=values.get("delay_minutes"),
        hour=values.get("hour"), minute=values.get("minute", 0), at=values.get("at"),
        sources=sources,
        consented=consented,
    )
    details = (
        f" Fonti opt-in: {', '.join(task['sources'])}."
        if kind == "briefing" else ""
    )
    return (
        f"Task pianificato per {task['next_run']} (ID {task['id']}). "
        f"Jarvis deve essere in esecuzione.{details}"
    )


TOOL = {
    "name": "schedule_task",
    "description": (
        "Pianifica un promemoria vocale, il meteo o un briefing. Usa delay_minutes "
        "per 'tra 10 minuti', daily con hour e minute per ogni mattina, interval "
        "con delay_minutes per intervalli, o at in ISO 8601 per una data precisa. "
        "Non pianifica comandi di sistema arbitrari."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "kind": {"type": "STRING", "enum": ["reminder", "weather", "briefing"]},
            "message": {"type": "STRING", "description": "Testo del promemoria o città per il meteo."},
            "schedule": {"type": "STRING", "enum": ["once", "daily", "interval"]},
            "sources": {
                "type": "ARRAY",
                "items": {"type": "STRING", "enum": ["weather", "news", "tasks"]},
                "description": "Richiesto per briefing: selezione esplicita delle fonti.",
            },
            "consent": {"type": "BOOLEAN", "description": "Richiesto per briefing."},
            "delay_minutes": {"type": "INTEGER"},
            "hour": {"type": "INTEGER"},
            "minute": {"type": "INTEGER"},
            "at": {"type": "STRING", "description": "Data e ora ISO 8601."},
        },
        "required": ["kind", "schedule"],
    },
    "risk_class": "write",
    "handler": schedule_task,
}
