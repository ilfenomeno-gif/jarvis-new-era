"""Long-run tests: checkpoints, limits, interruption, resume, final report (fake provider)."""

import json

from plugins import subagents
from plugins.fs_sandbox import FsSandbox


class Fake:
    def __init__(self, on_call=None):
        self.n = 0
        self.on_call = on_call

    def chat(self, messages, max_tokens=2048):
        self.n += 1
        if self.on_call:
            self.on_call(self.n)
        return f"## Findings\n- item {self.n} [src](https://example.com/{self.n})\n## Assumptions\n- a{self.n}\n"


def make(tmp_path, fake):
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    return subagents.Supervisor(
        sandbox=FsSandbox(allowed_roots=[str(root)], config_path=tmp_path / "none.json"),
        config={},
        provider_factory=lambda n, c, model=None: fake,
    ), root


STEPS = [{"role": "researcher", "task": "a"}, {"role": "architect", "task": "b"}, {"role": "reviewer", "task": "c"}]


def test_full_run_writes_report_and_artifacts(tmp_path):
    sup, root = make(tmp_path, Fake())
    out = sup.start("build X", "x", steps=STEPS)
    assert out["status"] == "completed" and out["ok"]
    report = open(out["report"], encoding="utf-8").read()
    assert "build X" in report and "https://example.com/1" in report and "a2" in report
    assert "researcher" in report and "completed" in report
    assert len(list((root / ".artifacts" / "x").glob("step-*.md"))) == 3
    assert json.loads((root / ".plan" / "x.json").read_text())["queue"] == []


def test_report_lists_skipped_existing_files(tmp_path):
    write = '{"tool": "fs_sandbox.write_file", "args": {"path": "todo.py", "content": "x = 1\\n"}}'
    replies = iter([write, "done", write, "done"])

    class Scripted:
        def chat(self, messages, max_tokens=2048):
            return next(replies)

    sup, root = make(tmp_path, Scripted())
    sup.start("g", "x", steps=[{"role": "implementer", "task": "a"}])
    out = sup.start("g", "x", steps=[{"role": "implementer", "task": "a"}])
    report = open(out["report"], encoding="utf-8").read()
    assert "## Files skipped (already exist)" in report
    assert "x/todo.py" in report.split("## Files skipped (already exist)")[1].split("## Sources")[0]


def test_step_limit_interrupts_then_resume_finishes(tmp_path):
    sup, root = make(tmp_path, Fake())
    first = sup.start("g", "x", steps=STEPS, max_steps=2)
    assert first["status"] == "interrupted" and "step limit" in first["reason"]
    plan = sup.load_plan("x")
    assert len(plan["steps"]) == 2 and len(plan["queue"]) == 1
    sup2, _ = make(tmp_path, Fake())  # fresh instance: state comes only from the checkpoint
    second = sup2.resume("x")
    assert second["status"] == "completed"
    assert [s["id"] for s in sup2.load_plan("x")["steps"]] == [1, 2, 3]


def test_budget_exhaustion_leaves_step_queued(tmp_path):
    sup, _ = make(tmp_path, Fake())
    out = sup.start("g", "x", steps=STEPS, max_model_calls=2)
    assert out["status"] == "interrupted" and "budget" in out["reason"]
    plan = sup.load_plan("x")
    assert len(plan["steps"]) == 2 and len(plan["queue"]) == 1


def test_clean_stop_between_calls(tmp_path):
    holder = {}
    fake = Fake(on_call=lambda n: holder["sup"].stop() if n == 1 else None)
    sup, _ = make(tmp_path, fake)
    holder["sup"] = sup
    out = sup.start("g", "x", steps=STEPS)
    assert out["status"] == "interrupted" and "stop" in out["reason"]
    assert len(sup.load_plan("x")["steps"]) == 1  # first step finished, second not started


def test_failure_is_reported(tmp_path):
    sup, _ = make(tmp_path, Fake())
    sup._factory = lambda *a, **k: None
    out = sup.start("g", "x", steps=STEPS)
    assert out["status"] == "failed" and not out["ok"]
    assert "failed" in open(out["report"], encoding="utf-8").read()


def test_planner_json_and_fallback(tmp_path):
    class Planner:
        def chat(self, messages, max_tokens=2048):
            return 'sure {"steps":[{"role":"architect","task":"t"},{"role":"bogus","task":"z"}]}'

    sup, _ = make(tmp_path, Planner())
    assert sup._plan_steps("g") == [{"role": "architect", "task": "t"}]
    sup2, _ = make(tmp_path, type("P", (), {"chat": lambda s, m, max_tokens=0: "nonsense"})())
    assert [s["role"] for s in sup2._plan_steps("g")] == list(sup2.DEFAULT_PIPELINE)
