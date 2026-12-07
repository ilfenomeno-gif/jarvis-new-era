from __future__ import annotations

import asyncio

import pytest

from agents.contracts import ActionContext
from capabilities.contracts import ToolCall, ToolReply
from capabilities.providers import FunctionCall
from core.audit_log import AuditLog
from core.memory_store import MemoryStore
from core.skills import SkillError, SkillRegistry
from kernel.dag import DAGCycleError, DAGTaskEngine
from kernel.events import EventBus, EventEnvelope
from orchestrator.conversation import ConversationOrchestrator, ConversationProviderError
from orchestrator.plugins import AgentRegistry
from providers.engine_pipeline import PipelineEngine, split_tts_clauses


def test_event_envelope_converts_and_dispatches_on_event_bus():
    received = []

    async def handler(evt):
        received.append(evt)

    async def _run():
        bus = EventBus()
        bus.subscribe("task.completed", handler)
        env = EventEnvelope(
            event_type="task.completed",
            source="wave_e",
            payload={"ok": True},
        )
        await bus.publish(env.to_event())
        bus.close()

    asyncio.run(_run())
    assert len(received) == 1
    assert received[0].payload["source"] == "wave_e"
    assert "trace_id" in received[0].payload
    assert "event_id" in received[0].payload


def test_dag_task_engine_runs_ready_nodes_and_rejects_cycles():
    dag = DAGTaskEngine()
    dag.add_node("a", lambda _d: 2)
    dag.add_node("b", lambda _d: 3)
    dag.add_node("c", lambda d: d["a"] + d["b"], deps=("a", "b"))

    results = asyncio.run(dag.run(max_concurrency=2))
    assert results == {"a": 2, "b": 3, "c": 5}

    cyclic = DAGTaskEngine()
    cyclic.add_node("x", lambda _d: 1, deps=("y",))
    cyclic.add_node("y", lambda _d: 2, deps=("x",))
    with pytest.raises(DAGCycleError):
        cyclic.validate()


def test_conversation_parallel_tools_opt_in_and_default_compatibility():
    class _ReadPlugin:
        risk_class = "read"

        def __init__(self, name: str, out: str) -> None:
            self.name = name
            self._out = out

        async def execute(self, call: ToolCall, context: ActionContext) -> ToolReply:
            await asyncio.sleep(0.02)
            return ToolReply(
                call_id=call.call_id, name=call.name, status="done", content=self._out
            )

    class _MultiCallLLM:
        caps = {"tools": True}

        def __init__(self):
            self.round = 0

        async def chat(self, messages, tools=None, *, stream=True):
            self.round += 1
            if self.round == 1:
                yield {
                    "tool_calls": [
                        FunctionCall(id="c1", name="t1", args={}),
                        FunctionCall(id="c2", name="t2", args={}),
                    ]
                }
            else:
                yield {"text": "done both"}

    reg = AgentRegistry([_ReadPlugin("t1", "one"), _ReadPlugin("t2", "two")])

    default_orch = ConversationOrchestrator(
        _MultiCallLLM(), session_id="s-default", agents=reg
    )
    with pytest.raises(ConversationProviderError, match="one tool call"):
        asyncio.run(default_orch.respond("go"))

    parallel_orch = ConversationOrchestrator(
        _MultiCallLLM(),
        session_id="s-par",
        agents=reg,
        parallel_tools=True,
    )
    reply = asyncio.run(parallel_orch.respond("go"))
    assert reply == "done both"


def test_memory_store_knowledge_graph_and_hybrid_search_redact_secrets(tmp_path):
    store = MemoryStore(tmp_path / "kg.sqlite3")
    try:
        store.remember("project", "alpha", "Local assistant graph")
        store.upsert_entity(
            "jarvis",
            "system",
            "Jarvis Token sk-proj-topsecretvalue99999",
            {"note": "AIzaSySecretLeakValue123456789012345678"},
        )
        store.upsert_entity("sqlite", "database", "SQLite Store")
        store.link_entities("jarvis", "USES", "sqlite", {"mode": "wal"})

        neighbors = store.query_neighbors("jarvis", relation="USES")
        assert len(neighbors) == 1
        assert neighbors[0]["dst_id"] == "sqlite"
        assert "topsecretvalue" not in neighbors[0]["src_label"]

        hits = store.hybrid_search("SQLite Jarvis")
        assert len(hits) >= 2
        assert all("topsecretvalue" not in str(h) for h in hits)
        assert all("SecretLeakValue" not in str(h) for h in hits)
    finally:
        store.close()


def test_split_tts_clauses_and_pipeline_barge_in():
    clauses = split_tts_clauses(
        "Primo periodo breve. Secondo periodo; terzo periodo finale!",
        min_chars=10,
    )
    assert len(clauses) >= 2

    class _DummyLLM:
        caps = {"tools": False}

    class _DummyTTS:
        caps = {}

        async def speak(self, text: str, **_kw):
            yield b"\x00\x01" * 16
            await asyncio.sleep(0.05)
            yield b"\x02\x03" * 16

    async def _exercise():
        engine = PipelineEngine(_DummyLLM(), tts=_DummyTTS(), barge_in=True)
        assert engine.caps["barge_in"] is True
        task = asyncio.create_task(engine._speak("Ciao! Benvenuto nel sistema."))
        await asyncio.sleep(0.01)
        engine.cancel_speaking()
        await task
        await engine.close()

    asyncio.run(_exercise())


def test_skill_registry_blocks_and_audits_review_required_skills(tmp_path):
    skills_dir = tmp_path / "skills"
    sdir = skills_dir / "demo-skill"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        "description: Demo\n"
        "risk_class: write\n"
        "status: review_required\n"
        "---\n\nBody text\n",
        encoding="utf-8",
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    reg = SkillRegistry(skills_dir, tmp_path / "state.json", audit)
    reg.load()
    assert reg.get("demo-skill").status == "review_required"

    with pytest.raises(SkillError, match="review_required"):
        reg.activate("demo-skill")
    with pytest.raises(SkillError, match="review_required"):
        reg.read_body("demo-skill", enforce_review=True)

    log_lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert '"outcome": "blocked"' in log_lines


def test_dag_task_engine_runs_sync_nodes_in_parallel_and_enforces_timeout():
    import time

    from kernel.dag import DAGExecutionError

    dag = DAGTaskEngine()

    def slow_sync_a(_d):
        time.sleep(0.08)
        return "A"

    def slow_sync_b(_d):
        time.sleep(0.08)
        return "B"

    dag.add_node("a", slow_sync_a)
    dag.add_node("b", slow_sync_b)
    dag.add_node("c", lambda d: d["a"] + d["b"], deps=("a", "b"))

    t0 = time.monotonic()
    results = asyncio.run(dag.run(max_concurrency=2))
    wall = time.monotonic() - t0
    assert results == {"a": "A", "b": "B", "c": "AB"}
    assert wall < 0.14

    timed_out = DAGTaskEngine()
    timed_out.add_node("slow", lambda _d: time.sleep(0.25), timeout_seconds=0.05)
    with pytest.raises(DAGExecutionError) as exc_info:
        asyncio.run(timed_out.run())
    assert isinstance(exc_info.value.errors["slow"], TimeoutError)

