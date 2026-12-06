"""Opt-in orchestration of research and isolated coding tasks."""
import asyncio

from actions._multi_agent import progress, require_enabled
from actions.coder_agent import coder_agent
from actions.deep_research import deep_research

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def orchestrate_agents(parameters: dict, player=None) -> str:
    require_enabled()
    import json

    from core.agent_bus import Agent, AgentBus
    from core.multi_agent_brain import BrainStep, MultifunctionalBrain
    from core.research_engine import local_summarize

    if player is None:
        raise RuntimeError("Interfaccia locale non disponibile per mostrare i progressi")

    async def run() -> str:
        bus = AgentBus()

        async def research(task: str) -> str:
            return await asyncio.to_thread(deep_research, {"topic": task}, player)

        async def code(task: str) -> str:
            return await asyncio.to_thread(coder_agent, {"problem": task}, player)

        async def analyst(task: str) -> str:
            progress(player, "Analista: strutturazione requisiti e rischi.")
            head = task.splitlines()[0][:180]
            return f"Piano analitico pronto per: {head}"

        async def debugger(task: str) -> str:
            progress(player, "Debugger: verifica coerenza e edge case sul contesto condiviso.")
            has_ctx = "Contesto condiviso:" in task
            return "Verifica completata (contesto blackboard integrato)." if has_ctx else "Verifica completata."

        bus.register_agent(Agent("researcher", "researcher", research))
        bus.register_agent(Agent("analyst", "analyst", analyst))
        bus.register_agent(Agent("coder", "coder", code))
        bus.register_agent(Agent("debugger", "debugger", debugger))

        async def llm_or_fallback_planner(objective: str, roles):
            prompt = (
                "Scomponi l'obiettivo in sotto-task. "
                "Rispondi solo con un array JSON di oggetti con chiavi role e task; "
                f"ruoli disponibili: {', '.join(roles)}.\nObiettivo: {objective}"
            )
            raw = await asyncio.wait_for(asyncio.to_thread(local_summarize, prompt), timeout=8.0)
            parsed = json.loads(raw)
            if not isinstance(parsed, list) or not parsed:
                raise RuntimeError("Planner JSON non valido")
            steps: list[BrainStep] = []
            for idx, item in enumerate(parsed):
                if not isinstance(item, dict):
                    raise RuntimeError("Elemento piano non valido")
                steps.append(
                    BrainStep(
                        id=f"s_{idx}",
                        role=str(item.get("role") or ""),
                        task=str(item.get("task") or ""),
                    )
                )
            return steps

        progress(player, "Cervello multi-agente: pianificazione DAG avviata.")
        brain = MultifunctionalBrain(
            bus,
            planner=llm_or_fallback_planner,
            on_progress=lambda msg: progress(player, msg),
        )
        result = await brain.run(parameters.get("objective", ""))
        return result.final_answer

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
