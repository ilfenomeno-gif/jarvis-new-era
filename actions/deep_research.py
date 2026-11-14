"""Opt-in deep research action."""
from actions._multi_agent import progress, require_enabled

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def deep_research(parameters: dict, player=None) -> str:
    require_enabled()
    from core.research_engine import ResearchEngine

    path = ResearchEngine().research(
        parameters.get("topic", ""), progress=lambda message: progress(player, message)
    )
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
