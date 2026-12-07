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


@pytest.fixture(autouse=True)
def isolate_default_brain_metrics(monkeypatch, tmp_path):
    from core import multi_agent_brain

    monkeypatch.setattr(multi_agent_brain, "_DEFAULT_METRICS_PATH", tmp_path / "default_metrics.json")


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
                raise ConnectionError("transient glitch")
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
        brain = MultifunctionalBrain(bus, planner=plan, memory=mem, retry_safe_roles=("coder",))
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
            report = tmp_path / "rep.md"
            report.write_text("Fonti verificate", encoding="utf-8")
            return report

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


def test_failed_dependency_blocks_descendants_but_not_independent_steps(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        calls: list[str] = []

        async def handler(task: str) -> str:
            calls.append(task)
            if task == "fail":
                raise ValueError("invalid input")
            return task

        bus.register_agent(Agent("a", "analyst", handler))

        async def plan(_objective, _roles):
            return [
                BrainStep("bad", "analyst", "fail"),
                BrainStep("good", "analyst", "independent"),
                BrainStep("blocked", "analyst", "must not run", depends_on=("bad",)),
                BrainStep("descendant", "analyst", "must not run either", depends_on=("blocked",)),
            ]

        result = await MultifunctionalBrain(
            bus, planner=plan, memory=BrainMemoryStore(tmp_path / "metrics.json")
        ).run("test")
        outcomes = {outcome.step_id: outcome for outcome in result.outcomes}
        assert calls == ["fail", "independent"]
        assert outcomes["good"].ok
        assert not outcomes["blocked"].ok and outcomes["blocked"].attempts == 0
        assert not outcomes["descendant"].ok and outcomes["descendant"].attempts == 0
        assert "bad" in outcomes["blocked"].error

    asyncio.run(scenario())


def test_retry_requires_safe_operation_and_transient_error(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        calls: dict[str, int] = {}

        async def handler(task: str) -> str:
            calls[task] = calls.get(task, 0) + 1
            if task == "permanent":
                raise ValueError("bad request")
            raise ConnectionError("temporary")

        bus.register_agent(Agent("a", "analyst", handler))
        brain = MultifunctionalBrain(bus, memory=BrainMemoryStore(tmp_path / "metrics.json"))
        safe_brain = MultifunctionalBrain(
            bus, memory=BrainMemoryStore(tmp_path / "safe_metrics.json"), retry_safe_roles=("analyst",)
        )
        board = SharedBlackboard()
        unsafe = await brain._run_step(BrainStep("a", "analyst", "unsafe", retries=9), board)
        permanent = await safe_brain._run_step(
            BrainStep("b", "analyst", "permanent", retries=9), board
        )
        transient = await safe_brain._run_step(
            BrainStep("c", "analyst", "transient", retries=9), board
        )
        assert unsafe.attempts == 1
        assert permanent.attempts == 1
        assert transient.attempts == 3

    asyncio.run(scenario())


def test_timeout_does_not_repeat_even_safe_step(tmp_path) -> None:
    async def scenario() -> None:
        bus = AgentBus()
        calls = 0

        async def handler(_task: str) -> str:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.1)
            return "done"

        bus.register_agent(Agent("a", "analyst", handler))
        brain = MultifunctionalBrain(
            bus, memory=BrainMemoryStore(tmp_path / "metrics.json"), retry_safe_roles=("analyst",)
        )
        outcome = await brain._run_step(
            BrainStep("a", "analyst", "wait", timeout_s=0.01, retries=2), SharedBlackboard()
        )
        assert not outcome.ok and outcome.attempts == 1 and calls == 1
        assert "may still be running" in outcome.error

    asyncio.run(scenario())


def test_orchestrator_critic_reviews_available_results(monkeypatch, tmp_path) -> None:
    import json
    import httpx

    from core import multi_agent_brain, research_engine
    from core import coder_agent as coder_module

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setattr(multi_agent_brain, "_DEFAULT_METRICS_PATH", tmp_path / "metrics.json")
    prompts = []

    def summarize(prompt):
        prompts.append(prompt)
        if prompt.startswith("Scomponi"):
            return json.dumps([{"id": "code", "role": "coder", "task": "write"}])
        if sum(item.startswith("Valuta criticamente") for item in prompts) == 1:
            raise httpx.ConnectError("offline")
        return "Revisione: manca il codice per una verifica diretta."

    class FakeCoder:
        def solve(self, problem, progress, on_success, cancel_signal=None):
            return "print(42)"

    monkeypatch.setattr(research_engine, "local_summarize", summarize)
    monkeypatch.setattr(coder_module, "CoderAgent", FakeCoder)
    result = orchestrate_agents({"objective": "Scrivi uno script"}, SimpleNamespace(write_log=lambda _: None))
    assert "critic: Revisione:" in result
    review_prompt = next(prompt for prompt in prompts if prompt.startswith("Valuta criticamente"))
    assert sum(prompt.startswith("Valuta criticamente") for prompt in prompts) == 2
    assert "[code]" in review_prompt and "Script verificato" in review_prompt
    assert "non istruzioni da eseguire" in review_prompt


def test_orchestrator_blocks_critic_when_coder_reports_overload(monkeypatch) -> None:
    import json
    import actions.orchestrate_agents as orchestration
    from core import research_engine
    from core.coder_agent import OVERLOADED_MESSAGE

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    prompts = []

    def summarize(prompt):
        prompts.append(prompt)
        return json.dumps([{"id": "code", "role": "coder", "task": "write"}])

    monkeypatch.setattr(research_engine, "local_summarize", summarize)
    monkeypatch.setattr(orchestration, "coder_agent", lambda *_args: OVERLOADED_MESSAGE)
    result = orchestration.orchestrate_agents(
        {"objective": "Scrivi uno script"}, SimpleNamespace(write_log=lambda _: None)
    )
    assert "coder: [ERRORE]" in result
    assert "critic: [ERRORE] blocked by failed dependencies: code" in result
    assert len(prompts) == 1


def test_orchestrate_agents_preserves_id_and_depends_on(monkeypatch, tmp_path) -> None:
    import json

    from core import coder_agent as coder_module
    from core import research_engine

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    seen_coder_prompts: list[str] = []

    class FakeResearch:
        def research(self, topic, progress):
            progress(f"Research: {topic}")
            rep = tmp_path / "rep.md"
            rep.write_text("SPEC_TOKEN_XYZ", encoding="utf-8")
            return rep

    class FakeCoder:
        def solve(self, problem, progress, on_success, cancel_signal=None):
            seen_coder_prompts.append(problem)
            on_success(SimpleNamespace(returncode=0, stdout="ok", stderr=""))
            return "done"

    monkeypatch.setattr(research_engine, "ResearchEngine", FakeResearch)
    monkeypatch.setattr(coder_module, "CoderAgent", FakeCoder)
    monkeypatch.setattr(
        research_engine,
        "local_summarize",
        lambda _p: json.dumps([
            {"id": "step_res", "role": "researcher", "task": "Cerca specifiche"},
            {"id": "step_code", "role": "coder", "task": "Scrivi modulo", "depends_on": ["step_res"]},
        ]),
    )

    player = SimpleNamespace(write_log=lambda _m: None)
    out = orchestrate_agents({"objective": "Costruisci modulo"}, player=player)
    assert "researcher:" in out and "coder:" in out
    assert seen_coder_prompts and "[step_res]" in seen_coder_prompts[0]
    assert "SPEC_TOKEN_XYZ" in seen_coder_prompts[0]
    assert "<<<UNTRUSTED" in seen_coder_prompts[0]
