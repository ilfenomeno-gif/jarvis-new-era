"""Delegate a research task through the agent bus."""
import asyncio

from actions._multi_agent import progress, require_enabled

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def delegate_research(parameters: dict, player=None) -> str:
    require_enabled()
    from core.agent_bus import Agent, AgentBus
    from core.research_engine import ResearchEngine

    async def dispatch() -> str:
        bus = AgentBus()

        async def research(topic: str) -> str:
            path = await asyncio.to_thread(
                ResearchEngine().research, topic, lambda message: progress(player, message)
            )
            return f"Ricerca delegata completata. Report salvato in: {path}"

        bus.register_agent(Agent(id="researcher", role="researcher", handle=research))
        await bus.broadcast("Attività assegnata al ricercatore")
        return await bus.dispatch_task("researcher", parameters.get("topic", ""))

    return asyncio.run(dispatch())


TOOL = {
    "name": "delegate_research",
    "description": "Delega un argomento al ricercatore multi-agente.",
    "risk_class": "write",
    "parameters": {
        "type": "OBJECT",
        "properties": {"topic": {"type": "STRING", "description": "Argomento da delegare."}},
        "required": ["topic"],
    },
    "handler": delegate_research,
}
