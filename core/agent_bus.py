"""Cooperative multi-agent messaging on the application event bus."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from kernel.events import Event, EventBus, Subscription

_LOG = logging.getLogger(__name__)
AgentHandler = Callable[[str], Awaitable[str]]
Planner = Callable[[str], Awaitable[Sequence[tuple[str, str]]]]


@dataclass
class Agent:
    id: str
    role: str
    handle: AgentHandler
    status: Literal["idle", "working"] = "idle"


class AgentBus:
    """Single-event-loop registry and typed event transport."""

    def __init__(self, events: EventBus | None = None):
        self.events = events if events is not None else EventBus()
        self._agents: dict[str, Agent] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def register_agent(self, agent: Agent) -> None:
        if not isinstance(agent, Agent):
            raise TypeError("agent must be an Agent")
        if not agent.id.strip() or not agent.role.strip() or not callable(agent.handle):
            raise ValueError("agent id, role and handler are required")
        if agent.id in self._agents:
            raise ValueError(f"agent already registered: {agent.id}")
        if agent.status != "idle":
            raise ValueError("new agent must be idle")
        self._agents[agent.id] = agent
        self._locks[agent.id] = asyncio.Lock()
        _LOG.info("[AGENT] Registrato %s (%s)", agent.id, agent.role)

    def agents(self) -> tuple[Agent, ...]:
        return tuple(self._agents.values())

    def roles(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(agent.role for agent in self._agents.values()))

    def agent_for_role(self, role: str) -> Agent | None:
        return next((a for a in self._agents.values() if a.role == role), None)

    def subscribe(self, handler: Callable[[Event], Awaitable[None]]) -> Subscription:
        return self.events.subscribe("agent.message", handler)

    async def broadcast(self, message: str) -> None:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be non-empty text")
        await self.events.publish(Event("agent.message", {"message": message}))

    async def dispatch_task(
        self, agent_id: str, task: str, *, timeout: float | None = None
    ) -> str:
        if not isinstance(task, str) or not task.strip():
            raise ValueError("task must be non-empty text")
        try:
            agent = self._agents[agent_id]
        except KeyError:
            raise ValueError(f"unknown agent: {agent_id}") from None
        async with self._locks[agent_id]:
            agent.status = "working"
            _LOG.info("[AGENT] Attività avviata: %s", agent.id)
            try:
                coro = agent.handle(task)
                result = (
                    await asyncio.wait_for(coro, timeout=timeout)
                    if timeout is not None
                    else await coro
                )
                if not isinstance(result, str):
                    raise TypeError("agent result must be text")
                return result
            finally:
                agent.status = "idle"
                _LOG.info("[AGENT] Attività terminata: %s", agent.id)


class OrchestratorAgent:
    def __init__(self, bus: AgentBus, planner: Planner | None = None):
        self.bus = bus
        self.planner = planner if planner is not None else self._plan

    async def _plan(self, objective: str) -> Sequence[tuple[str, str]]:
        from core.research_engine import local_summarize

        roles = sorted({agent.role for agent in self.bus.agents()})
        if not roles:
            raise ValueError("no agents registered")
        prompt = (
            "Scomponi l'obiettivo in massimo 4 sotto-task indipendenti. "
            "Rispondi solo con un array JSON di oggetti con chiavi role e task; "
            f"usa soltanto questi ruoli: {', '.join(roles)}.\nObiettivo: {objective}"
        )
        raw = await asyncio.to_thread(local_summarize, prompt)
        try:
            plan = json.loads(raw)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("Il planner non ha restituito JSON valido") from exc
        if not isinstance(plan, list) or not 1 <= len(plan) <= 4:
            raise ValueError("Il piano deve contenere da 1 a 4 sotto-task")
        result = []
        for item in plan:
            if not isinstance(item, dict) or not isinstance(item.get("role"), str) or not isinstance(item.get("task"), str):
                raise ValueError("Sotto-task non valido")
            if len(item["task"]) > 500:
                raise ValueError("Sotto-task troppo lungo")
            result.append((item["role"], item["task"]))
        return result

    async def run(self, objective: str) -> list[tuple[str, str]]:
        if not isinstance(objective, str) or not objective.strip():
            raise ValueError("objective must be non-empty text")
        plan = await self.planner(objective)
        if not plan:
            raise ValueError("planner returned an empty plan")
        agents = {agent.role: agent for agent in self.bus.agents()}
        for role, task in plan:
            if role not in agents:
                raise ValueError(f"no agent for role: {role}")
            if not isinstance(task, str) or not task.strip():
                raise ValueError("planned task must be non-empty text")
        results = []
        for role, task in plan:
            results.append((role, await self.bus.dispatch_task(agents[role].id, task)))
        return results
