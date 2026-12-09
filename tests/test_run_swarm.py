from __future__ import annotations

import json
import threading

import main
from core import tool_slim
from plugins import run_swarm, subagents

WAIT = 5


class FakeSupervisor:
    calls: list[dict] = []
    gate: threading.Event
    fail: bool = False
    report = "workspace/.reports/fake.md"

    def __init__(self, memory=None, **kwargs):
        self.roles = {"researcher": 1, "architect": 1, "implementer": 1, "reviewer": 1, "browser": 1}
        self.plans: list[dict] = []

    def start(self, goal, project, steps=None, max_steps=12, max_model_calls=60, kind=None):
        FakeSupervisor.calls.append({"goal": goal, "project": project, "steps": steps, "kind": kind,
                                     "thread": threading.current_thread()})
        assert FakeSupervisor.gate.wait(WAIT)
        if FakeSupervisor.fail:
            raise RuntimeError("boom")
        return {"ok": True, "status": "completed", "reason": "", "steps_run": len(steps or []),
                "report": self.report, "folder": f"Projects/2026-01-01_{project}"}

    def load_plan(self, project):
        return {"project": project}

    def save_plan(self, plan):
        self.plans.append(plan)

    def _write_report(self, plan):
        return "workspace/.reports/failed.md"


class FakePlayer:
    def __init__(self):
        self.said: list[str] = []
        self.logs: list[str] = []
        self.done = threading.Event()

    def request_say(self, text):
        self.said.append(text)
        self.done.set()

    def write_log(self, text):
        self.logs.append(text)


def _patch(monkeypatch, fail=False):
    FakeSupervisor.calls = []
    FakeSupervisor.gate = threading.Event()
    FakeSupervisor.fail = fail
    monkeypatch.setattr(subagents, "Supervisor", FakeSupervisor)
    monkeypatch.setattr(subagents, "_default_memory", lambda: None)


def _join(project):
    subagents._RUNS[project][1].join(WAIT)


def test_run_swarm_returns_immediately_and_runs_in_background(monkeypatch):
    _patch(monkeypatch)
    player = FakePlayer()
    out = json.loads(run_swarm.run({"goal": "cerca X", "project_name": "swarm-bg"}, player=player))

    # The supervisor is still blocked on the gate, yet the tool already answered.
    assert out["ok"] and out["started"] == "swarm-bg"
    assert "avviato in background" in out["message"]
    thread = subagents._RUNS["swarm-bg"][1]
    assert thread.is_alive() and not player.said

    FakeSupervisor.gate.set()
    assert player.done.wait(WAIT)
    _join("swarm-bg")
    call = FakeSupervisor.calls[0]
    assert call["thread"] is not threading.main_thread()
    assert (call["goal"], call["project"]) == ("cerca X", "swarm-bg")
    assert [s["role"] for s in call["steps"]] == ["researcher", "implementer", "reviewer"]
    assert "workspace/.reports/fake.md" in player.said[0]
    assert "completato con successo" in player.said[0]
    assert "Projects/2026-01-01_swarm-bg" in player.said[0]
    assert any("fake.md" in line for line in player.logs)


def test_run_swarm_passes_project_type_and_index_action(monkeypatch, tmp_path):
    _patch(monkeypatch)
    FakeSupervisor.gate.set()
    player = FakePlayer()
    run_swarm.run({"goal": "g", "project_name": "swarm-kind", "project_type": "research"}, player=player)
    assert player.done.wait(WAIT)
    _join("swarm-kind")
    assert FakeSupervisor.calls[0]["kind"] == "research"

    class Box:
        roots = [tmp_path]

    monkeypatch.setattr(run_swarm, "FsSandbox", Box)
    out = json.loads(run_swarm.run({"action": "index"}))
    assert out["ok"] and (tmp_path / "INDEX.md").is_file()
    assert json.loads(run_swarm.run({"action": "nope"}))["ok"] is False


def test_run_swarm_rejects_duplicate_running_project(monkeypatch):
    _patch(monkeypatch)
    player = FakePlayer()
    assert json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-dup"}, player=player))["ok"]
    again = json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-dup"}, player=player))
    assert not again["ok"] and "already running" in again["error"]
    FakeSupervisor.gate.set()
    assert player.done.wait(WAIT)
    _join("swarm-dup")


def test_run_swarm_exception_is_reported_not_raised(monkeypatch):
    _patch(monkeypatch, fail=True)
    FakeSupervisor.gate.set()
    player = FakePlayer()
    out = json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-fail"}, player=player))
    assert out["ok"]
    assert player.done.wait(WAIT)
    _join("swarm-fail")
    assert "RuntimeError: boom" in player.said[0]
    assert "failed.md" in player.said[0]


def test_run_swarm_survives_broken_player(monkeypatch):
    _patch(monkeypatch)
    FakeSupervisor.gate.set()

    class Broken:
        def request_say(self, text):
            raise RuntimeError("no session")

        def write_log(self, text):
            raise RuntimeError("no ui")

    assert json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-broken"}, player=Broken()))["ok"]
    _join("swarm-broken")
    assert not subagents._RUNS["swarm-broken"][1].is_alive()


def test_run_swarm_custom_roles_and_validation(monkeypatch):
    _patch(monkeypatch)
    FakeSupervisor.gate.set()
    player = FakePlayer()
    out = json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-roles", "roles": ["browser", "reviewer"]}, player=player))
    assert out["ok"]
    assert player.done.wait(WAIT)
    _join("swarm-roles")
    assert [s["role"] for s in FakeSupervisor.calls[0]["steps"]] == ["browser", "reviewer"]
    bad = json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-bad", "roles": ["supervisor"]}))
    assert not bad["ok"] and "supervisor" in bad["error"]
    assert len(FakeSupervisor.calls) == 1
    assert not json.loads(run_swarm.run({"goal": "", "project_name": "p"}))["ok"]
    assert not json.loads(run_swarm.run({"goal": "g", "project_name": ""}))["ok"]


def test_run_swarm_is_a_valid_plugin_and_reaches_gemini():
    assert run_swarm.PLUGIN["name"] == "run_swarm"
    assert set(run_swarm.PLUGIN["parameters"]["properties"]) >= {"goal", "project_name", "roles"}
    for name in ("run_swarm", "subagents", "fs_sandbox", "mcp_gateway"):
        assert name in tool_slim.KEEP_TOOLS
    slim = tool_slim.slim_declaration({k: v for k, v in run_swarm.PLUGIN.items() if k != "sandboxed"})
    assert len(slim["description"]) <= tool_slim.MAX_DESCRIPTION


def test_swarm_policy_mentions_run_swarm():
    assert "NON usare i tuoi worker nativi" in main.SWARM_POLICY
    assert "`run_swarm`" in main.SWARM_POLICY
