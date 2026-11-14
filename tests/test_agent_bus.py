import asyncio

import pytest

from core.agent_bus import Agent, AgentBus, OrchestratorAgent
from kernel.events import EventBus


@pytest.mark.asyncio
async def test_dispatch_broadcast_and_status():
    bus = AgentBus(EventBus())
    messages = []
    gate = asyncio.Event()

    async def receive(event):
        messages.append(event.payload["message"])

    async def work(task):
        assert agent.status == "working"
        await gate.wait()
        return task.upper()

    agent = Agent("r1", "researcher", work)
    bus.register_agent(agent)
    with pytest.raises(ValueError):
        bus.register_agent(agent)
    bus.subscribe(receive)
    await bus.broadcast("hello")
    pending = asyncio.create_task(bus.dispatch_task("r1", "study"))
    await asyncio.sleep(0)
    assert agent.status == "working"
    gate.set()
    assert await pending == "STUDY"
    assert agent.status == "idle"
    assert messages == ["hello"]


@pytest.mark.asyncio
async def test_orchestrator_validates_plan_before_dispatch():
    bus = AgentBus()
    calls = []

    async def work(task):
        calls.append(task)
        return task

    async def plan(_objective):
        return [("researcher", "find"), ("missing", "write")]

    bus.register_agent(Agent("r", "researcher", work))
    with pytest.raises(ValueError, match="no agent"):
        await OrchestratorAgent(bus, plan).run("objective")
    assert not calls


@pytest.mark.asyncio
async def test_agent_status_resets_on_error():
    bus = AgentBus()

    async def fail(_task):
        raise RuntimeError("failed")

    agent = Agent("a", "coder", fail)
    bus.register_agent(agent)
    with pytest.raises(RuntimeError, match="failed"):
        await bus.dispatch_task("a", "task")
    assert agent.status == "idle"


@pytest.mark.asyncio
async def test_orchestrator_assigns_subtasks_to_matching_roles():
    bus = AgentBus()

    async def work(task):
        return "done: " + task

    async def plan(objective):
        assert objective == "objective"
        return [("researcher", "find sources"), ("coder", "write code")]

    bus.register_agent(Agent("r", "researcher", work))
    bus.register_agent(Agent("c", "coder", work))
    assert await OrchestratorAgent(bus, plan).run("objective") == [
        ("researcher", "done: find sources"), ("coder", "done: write code")
    ]
