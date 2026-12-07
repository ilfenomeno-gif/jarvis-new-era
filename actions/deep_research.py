"""Opt-in deep research action."""
from actions._multi_agent import progress, require_enabled

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def run_research(topic: str, player=None):
    require_enabled()
    from core.research_engine import ResearchEngine

    return ResearchEngine().research(
        topic, progress=lambda message: progress(player, message)
    )


def deep_research(parameters: dict, player=None) -> str:
    path = run_research(parameters.get("topic", ""), player)
    return f"Ricerca completata. Report salvato in: {path}"


TOOL = {
    "name": "deep_research",
    "description": "Ricerca approfondita sul web con fonti; salva un report locale.",
    "risk_class": "write",
    "parameters": {
        "type": "OBJECT",
        "properties": {"topic": {"type": "STRING", "description": "Argomento della ricerca."}},
        "required": ["topic"],
    },
    "handler": deep_research,
}
