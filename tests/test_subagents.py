"""Sub-agent supervisor tests with a fake provider (no network)."""

import json

import pytest

from plugins import subagents
from plugins.fs_sandbox import FsSandbox


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, max_tokens=2048):
        self.seen.append(messages)
        return self.replies.pop(0)


def make(tmp_path, replies, web=None):
    root = tmp_path / "workspace"
    root.mkdir()
    fake = FakeProvider(replies)
    sup = subagents.Supervisor(
        sandbox=FsSandbox(allowed_roots=[str(root)], config_path=tmp_path / "none.json"),
        config={},
        provider_factory=lambda name, cfg, model=None: fake,
        web=web,
    )
    return sup, fake, root


def call(tool, **args):
    return json.dumps({"tool": tool, "args": args})


def test_roles_load_with_declared_tools():
    roles = subagents.load_roles()
    assert {"researcher", "architect", "implementer", "reviewer", "prompt_engineer"} <= set(roles)
    assert "fs_sandbox.write_file" in roles["implementer"].tools
    assert not any(t.startswith("fs_sandbox.write") for t in roles["reviewer"].tools)
    for role in roles.values():
        for word in ("## Task", "## Constraints", "## Output format", "## Directives", "## Tools"):
            assert word in role.prompt


def test_undeclared_tool_denied(tmp_path):
    sup, fake, root = make(tmp_path, [call("fs_sandbox.write_file", path="x.txt", content="hi"), "done"])
    out = sup.delegate("reviewer", "review", project="p")
    assert out["ok"]
    assert "not declared" in fake.seen[-1][-1]["content"]
    assert not (root / "p" / "x.txt").exists()


def test_writes_go_through_sandbox_and_are_audited(tmp_path):
    sup, fake, root = make(tmp_path, [
        call("fs_sandbox.write_file", path="src/a.py", content="print(1)"),
        "## Files\n- src/a.py\n## Assumptions\n- python 3\n",
    ])
    out = sup.delegate("implementer", "write", project="p")
    assert (root / "p" / "src" / "a.py").read_text() == "print(1)"
    assert any(k == "created" for k in out["files"].values())
    assert out["assumptions"] == ["python 3"]


def test_sandbox_blocks_escape_and_secrets(tmp_path):
    sup, fake, root = make(tmp_path, [
        call("fs_sandbox.write_file", path="../evil.txt", content="x"),
        call("fs_sandbox.write_file", path=".env", content="K=1"),
        "done",
    ])
    sup.delegate("implementer", "write", project="p")
    assert not (tmp_path / "evil.txt").exists()
    assert not (root / "p" / ".env").exists()


def test_plan_persists(tmp_path):
    sup, _, root = make(tmp_path, ["answer"])
    sup.delegate("architect", "design", project="proj")
    plan = json.loads((root / ".plan" / "proj.json").read_text())
    assert plan["steps"][0]["role"] == "architect" and plan["steps"][0]["status"] == "done"
    assert sup.load_plan("proj")["steps"][0]["output"] == "answer"


def test_agents_cannot_write_state_dirs(tmp_path):
    sup, _, root = make(tmp_path, [call("fs_sandbox.write_file", path="../.plan/x.json", content="{}"), "done"])
    sup.delegate("implementer", "t", project="p")
    assert not (root / ".plan" / "x.json").exists()


def test_implementer_prose_without_write_tool_fails(tmp_path):
    sup, _, root = make(tmp_path, ["Ecco il file: ```# cheatsheet```"])
    out = sup.delegate("implementer", "write", project="p")
    assert not out["ok"] and out["error"] == "implementer did not call a write tool"
    step = sup.load_plan("p")["steps"][0]
    assert step["status"] == "failed" and step["error"] == "implementer did not call a write tool"


def test_workspace_prefix_is_stripped(tmp_path):
    sup, _, root = make(tmp_path, [call("fs_sandbox.write_file", path="workspace/test.md", content="hi"), "done"])
    sup.delegate("implementer", "write", project="p")
    assert (root / "p" / "test.md").read_text() == "hi"
    assert not (root / "p" / "workspace").exists()


def test_unknown_role_bad_project_no_provider(tmp_path):
    sup, _, _ = make(tmp_path, [])
    assert not sup.delegate("nope", "t")["ok"]
    assert not sup.delegate("reviewer", "t", project="../x")["ok"]
    sup._factory = lambda *a, **k: None
    out = sup.delegate("reviewer", "t")
    assert not out["ok"] and "no provider" in out["error"]


def test_secrets_redacted(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_API_KEY", "supersecretvalue")
    sup, _, _ = make(tmp_path, ["key is supersecretvalue"])
    assert "supersecretvalue" not in sup.delegate("reviewer", "t")["output"]


def test_web_tool_collects_sources(tmp_path):
    class Web:
        @staticmethod
        def search(q, n, topic):
            return {"ok": True, "results": [{"title": "T", "url": "https://e.com/a"}]}

    sup, _, _ = make(tmp_path, [call("web_research.search", query="x"), "found"], web=Web)
    assert "https://e.com/a" in sup.delegate("researcher", "t", project="p")["sources"]
