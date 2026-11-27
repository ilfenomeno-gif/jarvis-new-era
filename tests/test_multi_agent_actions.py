from pathlib import Path

import pytest

from actions.coder_agent import coder_agent
from actions.deep_research import deep_research
from actions.delegate_research import delegate_research
from actions.orchestrate_agents import orchestrate_agents
from core.action_loader import discover_actions
from core.tool_router import ToolRouter


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("Jarvis, fai una ricerca approfondita su storia", "deep_research"),
        ("Jarvis, scrivi ed esegui uno script per le note", "multi_agent_coder"),
        ("Jarvis, delega al ricercatore la storia", "delegate_research"),
        ("Jarvis, coordina gli agenti per il progetto", "orchestrate_agents"),
    ],
)
def test_voice_routing_is_opt_in(monkeypatch, phrase, expected):
    declarations = [{"name": name} for name in (
        "deep_research", "multi_agent_coder", "delegate_research", "orchestrate_agents"
    )]
    monkeypatch.delenv("JARVIS_MULTI_AGENT", raising=False)
    assert expected not in {d["name"] for d in ToolRouter().select_for_request(phrase, declarations)}
    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    assert [d["name"] for d in ToolRouter().select_for_request(phrase, declarations)] == [expected]


def test_discovery_and_dispatch_are_gated(monkeypatch, tmp_path):
    # Isolated feature-flag test exercises direct dispatch without keyed HUD approval.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    action = tmp_path / "test_action.py"
    action.write_text(
        'FEATURE_FLAG = "JARVIS_MULTI_AGENT"\n'
        'def handler(parameters): return "ok"\n'
        'TOOL = {"name":"demo_agent", "description":"test", '
        '"parameters":{"type":"OBJECT","properties":{}}, "handler":handler}\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("JARVIS_MULTI_AGENT", raising=False)
    assert not discover_actions(tmp_path, logger=lambda _: None).has("demo_agent")
    with pytest.raises(RuntimeError, match="non è abilitato"):
        deep_research({"topic": "test"})
    with pytest.raises(RuntimeError, match="non è abilitato"):
        coder_agent({"problem": "test"})
    with pytest.raises(RuntimeError, match="non è abilitato"):
        delegate_research({"topic": "test"})
    with pytest.raises(RuntimeError, match="non è abilitato"):
        orchestrate_agents({"objective": "test"})
    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    assert discover_actions(tmp_path, logger=lambda _: None).run("demo_agent", {}) == "ok"


def test_actions_dispatch_progress_and_keep_code_local(monkeypatch, tmp_path):
    from core import coder_agent as coder_module
    from core import research_engine

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    class Player:
        def __init__(self):
            self.messages = []
        def write_log(self, message):
            self.messages.append(message)

    class FakeResearch:
        def research(self, topic, progress):
            progress(f"Ricercatore: {topic}")
            return tmp_path / "report.md"

    class FakeCoder:
        def solve(self, problem, progress, on_success, cancel_signal=None):
            progress(f"Programmatore: {problem}")
            from core.coder_agent import ExecutionResult
            on_success(ExecutionResult(0, "output locale", ""))
            return "print('private code')"

    monkeypatch.setattr(research_engine, "ResearchEngine", FakeResearch)
    monkeypatch.setattr(coder_module, "CoderAgent", FakeCoder)
    player = Player()
    assert "report.md" in deep_research({"topic": "LLM"}, player)
    assert "report.md" in delegate_research({"topic": "LLM"}, player)
    result = coder_agent({"problem": "test"}, player)
    assert "private code" not in result
    assert any("private code" in message for message in player.messages)
    assert any("output locale" in message for message in player.messages)
    assert sum("Ricercatore: LLM" in message for message in player.messages) == 2


def test_coder_action_returns_clean_message_when_local_provider_overloaded(monkeypatch):
    from core import coder_agent as module

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")

    class FakeCoder:
        def solve(self, *_args, **_kwargs):
            raise module.CoderServiceOverloaded(module.OVERLOADED_MESSAGE)

    monkeypatch.setattr(module, "CoderAgent", FakeCoder)
    player = type("Player", (), {"write_log": lambda *_args: None})()
    assert coder_agent({"problem": "test"}, player) == module.OVERLOADED_MESSAGE


def test_bundled_actions_are_registered_only_when_enabled(monkeypatch):
    # Isolated feature-flag test exercises direct dispatch without keyed HUD approval.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    directory = Path(__file__).resolve().parents[1] / "actions"
    expected = {"deep_research", "multi_agent_coder", "delegate_research", "orchestrate_agents"}
    monkeypatch.delenv("JARVIS_MULTI_AGENT", raising=False)
    disabled = discover_actions(directory, logger=lambda _: None)
    assert not expected & disabled.names()
    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    enabled = discover_actions(directory, logger=lambda _: None)
    assert expected <= enabled.names()
    assert expected <= {decl["name"] for decl in enabled.get_tool_declarations()}
    monkeypatch.delenv("JARVIS_MULTI_AGENT")
    assert "non è abilitato" in enabled.run("deep_research", {"topic": "test"})


def test_orchestration_runs_planned_roles(monkeypatch):
    from actions import orchestrate_agents as module
    from core import research_engine

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setattr(
        research_engine, "local_summarize",
        lambda _: '[{"role":"researcher","task":"find"},{"role":"coder","task":"code"}]',
    )
    monkeypatch.setattr(module, "deep_research", lambda parameters, player: parameters["topic"])
    monkeypatch.setattr(module, "coder_agent", lambda parameters, player: parameters["problem"])
    class Player:
        def write_log(self, message):
            pass

    assert orchestrate_agents({"objective": "test"}, Player()) == "researcher: find\ncoder: code"


def test_orchestration_rejects_invalid_plan_before_running(monkeypatch):
    from actions import orchestrate_agents as module
    from core import research_engine

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setattr(
        research_engine, "local_summarize",
        lambda _: '[{"role":"researcher","task":"find"},{"role":"unknown","task":"bad"}]',
    )
    calls = []
    monkeypatch.setattr(module, "deep_research", lambda parameters, player: calls.append(parameters))
    class Player:
        def write_log(self, message):
            pass

    with pytest.raises(ValueError, match="no agent"):
        orchestrate_agents({"objective": "test"}, Player())
    assert calls == []
