"""Opt-in orchestration of research and isolated coding tasks."""
import asyncio

from actions._multi_agent import progress, require_enabled
from actions.coder_agent import coder_agent
from actions.deep_research import deep_research

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def orchestrate_agents(parameters: dict, player=None) -> str:
    require_enabled()
    from core.agent_bus import Agent, AgentBus, OrchestratorAgent

    if player is None:
        raise RuntimeError("Interfaccia locale non disponibile per mostrare i progressi")

    async def run() -> str:
        bus = AgentBus()

        async def research(task: str) -> str:
            return await asyncio.to_thread(deep_research, {"topic": task}, player)

        async def code(task: str) -> str:
            return await asyncio.to_thread(coder_agent, {"problem": task}, player)

        bus.register_agent(Agent("researcher", "researcher", research))
        bus.register_agent(Agent("coder", "coder", code))
        progress(player, "Orchestratore: pianificazione dei sotto-task.")
        results = await OrchestratorAgent(bus).run(parameters.get("objective", ""))
        return "\n".join(f"{role}: {result}" for role, result in results)

    return asyncio.run(run())


TOOL = {
    "name": "orchestrate_agents",
    "description": "Scompone un obiettivo e coordina ricercatore e programmatore isolato.",
    "risk_class": "write",
    "parameters": {
        "type": "OBJECT",
        "properties": {"objective": {"type": "STRING", "description": "Obiettivo complesso."}},
        "required": ["objective"],
    },
    "handler": orchestrate_agents,
}
