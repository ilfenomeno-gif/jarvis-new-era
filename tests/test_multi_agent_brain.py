"""Tests for MultifunctionalBrain: parallel DAG execution, blackboard, retries & persistence."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication

from actions.orchestrate_agents import orchestrate_agents
from core.agent_bus import Agent, AgentBus
from core.multi_agent_brain import (
    BrainMemoryStore,
    BrainStep,
    MultifunctionalBrain,
    SharedBlackboard,
)
from ui_components.lab_ide import JarvisLabIdeWidget


def test_multifunctional_brain_runs_independent_steps_in_parallel_and_passes_blackboard_context(
    tmp_path,
) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        seen_prompts: dict[str, str] = {}

        async def researcher(task: str) -> str:
            await asyncio.sleep(0.08)
            return "API v2 docs ready"

        async def analyst(task: str) -> str:
            await asyncio.sleep(0.08)
            return "Risks: validate input"

        async def coder(task: str) -> str:
            seen_prompts["coder"] = task
            return "def solve(): return 42"

        bus.register_agent(Agent("res", "researcher", researcher))
        bus.register_agent(Agent("ana", "analyst", analyst))
        bus.register_agent(Agent("cod", "coder", coder))

        async def custom_plan(obj: str, _roles):
            return [
                BrainStep("s1", "researcher", f"R: {obj}"),
                BrainStep("s2", "analyst", f"A: {obj}"),
                BrainStep("s3", "coder", "Implementa soluzione", depends_on=("s1", "s2")),
            ]

        mem = BrainMemoryStore(tmp_path / "brain_metrics.json")
        brain = MultifunctionalBrain(bus, planner=custom_plan, memory=mem)

        t0 = time.monotonic()
        res = await brain.run("Crea modulo telemetry")
        wall_s = time.monotonic() - t0

        assert res.succeeded is True
        assert wall_s < 0.22  # s1 & s2 ran in parallel (~0.08s total, not 0.16s sequential)
        assert "[s1]" in seen_prompts["coder"] and "API v2 docs ready" in seen_prompts["coder"]
        assert "[s2]" in seen_prompts["coder"] and "Risks: validate input" in seen_prompts["coder"]
        assert "def solve(): return 42" in res.final_answer

    asyncio.run(scenario())


def test_multifunctional_brain_rejects_cyclic_dag(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        bus.register_agent(Agent("c1", "coder", lambda t: asyncio.sleep(0, result="ok")))

        async def cyclic(_obj: str, _roles):
            return [
                BrainStep("a", "coder", "task a", depends_on=("b",)),
                BrainStep("b", "coder", "task b", depends_on=("a",)),
            ]

        brain = MultifunctionalBrain(bus, planner=cyclic, memory=BrainMemoryStore(tmp_path / "m.json"))
        with pytest.raises(ValueError, match="cyclic"):
            await brain.run("cycle test")

    asyncio.run(scenario())


def test_multifunctional_brain_handles_timeout_and_retry_recovery(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        flaky_attempts = [0]

        async def flaky_coder(task: str) -> str:
            flaky_attempts[0] += 1
            if flaky_attempts[0] == 1:
                raise RuntimeError("transient glitch")
            return f"recovered on attempt {flaky_attempts[0]}"

        async def slow_debugger(_task: str) -> str:
            await asyncio.sleep(0.5)
            return "too late"

        bus.register_agent(Agent("cod", "coder", flaky_coder))
        bus.register_agent(Agent("dbg", "debugger", slow_debugger))

        async def plan(_obj: str, _roles):
            return [
                BrainStep("s_code", "coder", "write fn", retries=1, timeout_s=1.0),
                BrainStep("s_dbg", "debugger", "slow check", retries=0, timeout_s=0.05),
            ]

        mem = BrainMemoryStore(tmp_path / "metrics.json")
        brain = MultifunctionalBrain(bus, planner=plan, memory=mem)
        res = await brain.run("retry and timeout")

        by_id = {o.step_id: o for o in res.outcomes}
        assert by_id["s_code"].ok is True and by_id["s_code"].attempts == 2
        assert by_id["s_dbg"].ok is False and "timeout" in by_id["s_dbg"].error
        assert mem.role_stats("coder")["successes"] == 1
        assert mem.role_stats("debugger")["failures"] == 1

    asyncio.run(scenario())


def test_multifunctional_brain_fallback_planner_and_memory_persistence(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        bus.register_agent(Agent("r1", "researcher", lambda t: asyncio.sleep(0, result="found")))
        bus.register_agent(Agent("c1", "coder", lambda t: asyncio.sleep(0, result="coded")))

        async def broken_planner(_obj: str, _roles):
            raise RuntimeError("LLM offline")

        mpath = tmp_path / "brain_metrics.json"
        brain = MultifunctionalBrain(bus, planner=broken_planner, memory=BrainMemoryStore(mpath))
        res = await brain.run("Cerca e implementa parser JSON")

        assert res.succeeded is True
        assert mpath.is_file()
        reloaded = BrainMemoryStore(mpath)
        assert reloaded.role_stats("researcher")["runs"] == 1
        assert reloaded.role_stats("coder")["runs"] == 1

    asyncio.run(scenario())


def test_orchestrate_agents_uses_multifunctional_brain_with_feature_flag(monkeypatch, tmp_path) -> None:
    from core import coder_agent as coder_module
    from core import research_engine

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(research_engine, "local_summarize", lambda _p: "non-json")

    class FakeResearch:
        def research(self, topic, progress):
            progress(f"Ricerca ok: {topic[:30]}")
            return tmp_path / "rep.md"

    class FakeCoder:
        def solve(self, problem, progress, on_success, cancel_signal=None):
            progress("Codice ok")
            on_success(SimpleNamespace(returncode=0, stdout="42", stderr=""))
            return "print(42)"

    monkeypatch.setattr(research_engine, "ResearchEngine", FakeResearch)
    monkeypatch.setattr(coder_module, "CoderAgent", FakeCoder)

    logs: list[str] = []
    player = SimpleNamespace(write_log=logs.append)
    out = orchestrate_agents({"objective": "Analizza e scrivi script di test"}, player=player)

    assert "researcher:" in out
    assert "coder:" in out
    assert "debugger:" in out

    # Verify /brain slash command inside IDE
    app = QApplication.instance() or QApplication([])
    assert app is not None
    ide = JarvisLabIdeWidget()
    try:
        plan_txt = ide.send_to_jarvis("/brain crea parser telemetry e test")
        assert plan_txt and "s_coder [coder]" in plan_txt and "s_debugger [debugger]" in plan_txt
    finally:
        ide.stop_timers()
        ide.close()


def test_shared_blackboard_context_respects_dependencies() -> None:
    bb = SharedBlackboard()
    bb.write("s1", "researcher", "Dati API")
    bb.write("s2", "analyst", "Requisiti OK")
    bb.add_fact("Python 3.13")
    ctx = bb.context_for(["s2"])
    assert "Requisiti OK" in ctx and "Dati API" not in ctx and "Python 3.13" in ctx
