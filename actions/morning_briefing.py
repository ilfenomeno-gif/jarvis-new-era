"""Build an opt-in briefing with a timestamped status for each source."""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from core.scheduler import get_scheduler

FEATURE_FLAG = "JARVIS_DAILY_BRIEFING"
_SOURCES = frozenset({"weather", "news", "tasks"})
_SOURCE_LABELS = {
    "weather": "Meteo",
    "news": "Notizie",
    "tasks": "Task Jarvis",
}

def local_weather(city: str = "") -> str:
    from actions.web_search import _ddg_search, _run_bounded
    from memory.memory_manager import load_memory

    memory = load_memory()
    city_entry = memory.get("identity", {}).get("city", {})
    city = str(city or (city_entry.get("value", "") if isinstance(city_entry, dict) else "")).strip()
    if city:
        weather = _run_bounded(lambda: _ddg_search(f"meteo oggi {city}", max_results=3),
                               timeout=5.0, label="meteo")
        snippet = next((str(item.get("snippet", "")).strip() for item in weather or [] if item.get("snippet")), "")
        return f"Per il meteo a {city}: {snippet}" if snippet else f"Il meteo per {city} non è disponibile."
    return "Non conosco la tua città, quindi non posso fornire il meteo locale."


def build_briefing(parameters: dict | None = None) -> dict[str, Any]:
    if os.environ.get(FEATURE_FLAG) != "1":
        return {"ok": False, "error": "disabled"}
    values = parameters or {}
    if values.get("consent") is not True:
        return {"ok": False, "error": "explicit_consent_required"}
    sources = values.get("sources")
    if (
        not isinstance(sources, list)
        or not sources
        or any(not isinstance(source, str) or source not in _SOURCES for source in sources)
        or len(set(sources)) != len(sources)
    ):
        raise ValueError("Selezionare almeno una fonte opt-in, una sola volta ciascuna.")
    city = values.get("city", "")
    if not isinstance(city, str) or len(city) > 100:
        raise ValueError("city deve essere una stringa di massimo 100 caratteri.")
    city = city.strip()

    records: dict[str, dict[str, Any]] = {}
    for source in ("weather", "news", "tasks"):
        observed_at = datetime.now().astimezone().isoformat(timespec="seconds")
        if source not in sources:
            records[source] = {
                "status": "not_requested",
                "observed_at": observed_at,
                "items": [],
                "message": "Fonte non richiesta.",
            }
        elif source == "weather":
            records[source] = _weather_source(city, observed_at)
        elif source == "news":
            records[source] = _news_source(observed_at)
        else:
            records[source] = _tasks_source(observed_at)
    return {
        "ok": True,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "timezone": str(datetime.now().astimezone().tzinfo),
        "sources": records,
    }


def _weather_source(city: str, observed_at: str) -> dict[str, Any]:
    from actions.web_search import _ddg_search, _run_bounded
    from memory.memory_manager import load_memory

    try:
        if not city:
            memory = load_memory()
            city_entry = memory.get("identity", {}).get("city", {})
            city = str(
                city_entry.get("value", "") if isinstance(city_entry, dict) else ""
            ).strip()
    except (OSError, ValueError):
        city = ""
    if not city:
        return {
            "status": "unavailable",
            "observed_at": observed_at,
            "items": [],
            "message": "Località non configurata.",
        }
    results = _run_bounded(
        lambda: _ddg_search(f"meteo oggi {city}", max_results=3),
        timeout=5.0,
        label="briefing meteo",
    ) or []
    snippets = [
        str(item.get("snippet", "")).strip()
        for item in results
        if isinstance(item, dict) and item.get("snippet")
    ]
    return {
        "status": "available" if snippets else "unavailable",
        "observed_at": observed_at,
        "items": snippets[:3],
        "message": f"Località: {city}." if snippets else "Fonte meteo non disponibile.",
    }


def _news_source(observed_at: str) -> dict[str, Any]:
    from actions.web_search import _ddg_news, _run_bounded

    news = _run_bounded(lambda: _ddg_news("tecnologia ultime notizie", max_results=3),
                        timeout=5.0, label="notizie") or []
    headlines = [
        {
            "title": str(item.get("title", "")).strip(),
            "source": str(item.get("source", "")).strip(),
        }
        for item in news
        if isinstance(item, dict) and item.get("title")
    ][:3]
    return {
        "status": "available" if headlines else "unavailable",
        "observed_at": observed_at,
        "items": headlines,
        "message": "" if headlines else "Fonte notizie non disponibile.",
    }


def _tasks_source(observed_at: str) -> dict[str, Any]:
    try:
        today = datetime.now().astimezone().date()
        tasks = [
            {
                "at": datetime.fromisoformat(task["next_run"]).astimezone().isoformat(
                    timespec="minutes"
                ),
                "message": task["message"] or task["kind"],
            }
            for task in get_scheduler().list_tasks()
            if datetime.fromisoformat(task["next_run"]).astimezone().date() == today
        ]
    except (OSError, ValueError, RuntimeError):
        return {
            "status": "unavailable",
            "observed_at": observed_at,
            "items": [],
            "message": "Scheduler locale non disponibile.",
        }
    return {
        "status": "available",
        "observed_at": observed_at,
        "items": tasks,
        "message": "" if tasks else "Nessun task Jarvis pianificato per oggi.",
    }


def format_briefing(result: dict[str, Any]) -> str:
    if result.get("ok") is not True:
        if result.get("error") == "disabled":
            return "Briefing non disponibile: funzione disabilitata."
        return "Briefing non consegnato: fonti e consenso esplicito mancanti."
    sections = ["Briefing " + result["generated_at"] + "."]
    for source in ("weather", "news", "tasks"):
        record = result["sources"][source]
        label = _SOURCE_LABELS[source]
        status = {
            "available": "disponibile",
            "unavailable": "non disponibile",
            "not_requested": "non richiesta",
        }[record["status"]]
        heading = f"{label} ({status}, {record['observed_at']}): "
        if record["status"] == "not_requested":
            sections.append(heading + "fonte non richiesta.")
        elif record["status"] == "unavailable":
            sections.append(heading + record["message"])
        elif source == "weather":
            sections.append(heading + " ".join(record["items"]))
        elif source == "news":
            sections.append(
                heading + "; ".join(item["title"] for item in record["items"])
            )
        else:
            descriptions = [
                f"{item['at']}: {item['message']}" for item in record["items"]
            ]
            sections.append(
                heading + (
                    "; ".join(descriptions)
                    if descriptions else "nessuno per oggi."
                )
            )
    return " ".join(sections)


def morning_briefing(parameters: dict | None = None, **_context) -> str:
    return json.dumps(build_briefing(parameters), ensure_ascii=False)


TOOL = {
    "name": "morning_briefing",
    "description": (
        "Crea un briefing con timestamp e stato per ogni fonte selezionata "
        "(weather, news, tasks). Le fonti esterne sono interrogate solo se "
        "selezionate; richiede JARVIS_DAILY_BRIEFING=1 e consent=true."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {"type": "STRING"},
            "sources": {
                "type": "ARRAY",
                "items": {"type": "STRING", "enum": ["weather", "news", "tasks"]},
            },
            "consent": {"type": "BOOLEAN"},
        },
        "required": ["sources", "consent"],
    },
    "risk_class": "read",
    "handler": morning_briefing,
}
