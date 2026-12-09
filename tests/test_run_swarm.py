from __future__ import annotations

import json

import main
from core import tool_slim
from plugins import run_swarm, subagents


class FakeSupervisor:
    calls: list[dict] = []

    def __init__(self, memory=None, **kwargs):
        self.roles = {"researcher": 1, "architect": 1, "implementer": 1, "reviewer": 1, "browser": 1}

    def start(self, goal, project, steps=None, max_steps=12, max_model_calls=60):
        FakeSupervisor.calls.append({"goal": goal, "project": project, "steps": steps, "max_steps": max_steps})
        return {"ok": True, "status": "completed", "reason": "", "steps_run": len(steps or []), "report": self.report}


def _patch(monkeypatch, tmp_path, text="# Report\nall done"):
    report = tmp_path / "report.md"
    report.write_text(text, encoding="utf-8")
    FakeSupervisor.report = str(report)
    FakeSupervisor.calls = []
    monkeypatch.setattr(subagents, "Supervisor", FakeSupervisor)
    monkeypatch.setattr(subagents, "_default_memory", lambda: None)


def test_run_swarm_uses_default_roles_and_returns_report(monkeypatch, tmp_path):
    _patch(monkeypatch, tmp_path)
    out = json.loads(run_swarm.run({"goal": "cerca X", "project_name": "demo"}))
    assert out["ok"] and out["status"] == "completed"
    assert "all done" in out["report"]
    call = FakeSupervisor.calls[0]
    assert (call["goal"], call["project"]) == ("cerca X", "demo")
    assert [s["role"] for s in call["steps"]] == ["researcher", "implementer", "reviewer"]


def test_run_swarm_custom_roles_and_validation(monkeypatch, tmp_path):
    _patch(monkeypatch, tmp_path)
    out = json.loads(run_swarm.run({"goal": "g", "project_name": "p", "roles": ["browser", "reviewer"]}))
    assert [s["role"] for s in FakeSupervisor.calls[0]["steps"]] == ["browser", "reviewer"]
    assert out["ok"]
    bad = json.loads(run_swarm.run({"goal": "g", "project_name": "p", "roles": ["supervisor"]}))
    assert not bad["ok"] and "supervisor" in bad["error"]
    assert len(FakeSupervisor.calls) == 1
    assert not json.loads(run_swarm.run({"goal": "", "project_name": "p"}))["ok"]
    assert not json.loads(run_swarm.run({"goal": "g", "project_name": ""}))["ok"]


def test_run_swarm_truncates_long_report(monkeypatch, tmp_path):
    _patch(monkeypatch, tmp_path, "x" * (run_swarm.MAX_REPORT_CHARS * 2))
    out = json.loads(run_swarm.run({"goal": "g", "project_name": "p"}))
    assert len(out["report"]) < run_swarm.MAX_REPORT_CHARS + 200
    assert out["report_path"]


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
