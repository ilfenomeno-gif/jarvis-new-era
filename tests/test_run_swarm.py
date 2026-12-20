from __future__ import annotations

import asyncio
import json
import threading
import time
from types import SimpleNamespace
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

    normalize_parallel_tasks = subagents.Supervisor.normalize_parallel_tasks

    def start_parallel(self, goal, project, tasks, kind=None, max_model_calls=None):
        FakeSupervisor.calls.append({"goal": goal, "project": project, "tasks": tasks, "kind": kind,
                                     "max_model_calls": max_model_calls})
        assert FakeSupervisor.gate.wait(WAIT)
        return {"ok": True, "status": "completed", "reason": "", "report": self.report,
                "folder": f"Projects/2026-01-01_{project}", "final_report": "Projects/x/final_report.md"}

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
    monkeypatch.setattr(run_swarm, "NOTIFY_DELAY_S", 0)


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


def test_notify_stays_silent_when_the_task_failed_on_the_chrome_ban(monkeypatch):
    monkeypatch.setattr(run_swarm, "NOTIFY_DELAY_S", 0)
    player = FakePlayer()
    banned = {"ok": False, "status": "failed", "reason": "1/1 parallel task(s) failed (1: Chrome usage is banned in this task)"}
    run_swarm._notify(player, "nochrome", banned)
    assert player.said == [] and any("nochrome" in line for line in player.logs)
    run_swarm._notify(player, "other", {"ok": False, "status": "failed", "reason": "boom"})
    assert len(player.said) == 1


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
    assert "action='status'" in main.SWARM_POLICY


def test_valid_roles_match_prompts_and_are_advertised_to_gemini():
    roles = set(subagents.load_roles())
    assert set(run_swarm.VALID_ROLES) == roles
    prop = run_swarm.PLUGIN["parameters"]["properties"]["roles"]
    assert set(prop["items"]["enum"]) == roles
    slim = tool_slim.slim_declaration({k: v for k, v in run_swarm.PLUGIN.items() if k != "sandboxed"})
    slim_roles = slim["parameters"]["properties"]["roles"]
    assert set(slim_roles["items"]["enum"]) == roles
    assert "writer" in slim_roles["description"]
    assert "SOLO" in main.SWARM_POLICY and "NON inventare" in main.SWARM_POLICY
    for role in roles:
        assert role in main.SWARM_POLICY


def test_invented_roles_are_mapped_to_real_ones(monkeypatch):
    assert run_swarm._roles(["Writer", "critic", "reviewer"]) == ["implementer", "reviewer"]
    assert run_swarm._roles("writer, critic") == ["implementer", "reviewer"]
    assert run_swarm._roles(["supervisor"]) == ["supervisor"]
    _patch(monkeypatch)
    FakeSupervisor.gate.set()
    player = FakePlayer()
    out = json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-alias", "roles": ["writer", "critic"]}, player=player))
    assert out["ok"]
    assert player.done.wait(WAIT)
    _join("swarm-alias")
    assert [s["role"] for s in FakeSupervisor.calls[-1]["steps"]] == ["implementer", "reviewer"]


class FakeThread:
    def __init__(self, alive=True):
        self.alive = alive

    def is_alive(self):
        return self.alive


class PlanSupervisor:
    def __init__(self, plan):
        self.plan = plan

    def load_plan(self, project):
        return self.plan


def _plan(done, queued, started="2026-01-01T10:00:00", **extra):
    return {"project": "p", "status": "running", "started": started,
            "steps": [{"role": "researcher", "task": "t", "status": "done"} for _ in range(done)],
            "queue": [{"role": "implementer", "task": "scrivi il file"} for _ in range(queued)], **extra}


def test_status_computes_percentage_elapsed_and_current_step(monkeypatch):
    plan = _plan(2, 2)
    monkeypatch.setattr(subagents, "_RUNS", {"busy": (PlanSupervisor(plan), FakeThread()),
                                             "dead": (PlanSupervisor(plan), FakeThread(False))})
    monkeypatch.setattr(run_swarm, "_now", lambda: run_swarm._stamp("2026-01-01T10:01:30"))
    out = json.loads(run_swarm.run({"action": "status"}))
    assert out["active_processes"] == 1 and "recent" not in out
    proc = out["processes"][0]
    assert proc["project_name"] == "busy"
    assert proc["progress_percentage"] == 50.0 and (proc["steps_done"], proc["steps_total"]) == (2, 4)
    assert proc["elapsed_time"] == 90.0
    assert proc["current_step"] == "implementer: scrivi il file"


def test_status_falls_back_to_thread_start_time(monkeypatch):
    monkeypatch.setattr(subagents, "_RUNS", {"nostamp": (PlanSupervisor(_plan(0, 1, started=None)), FakeThread())})
    monkeypatch.setattr(run_swarm, "_STARTED", {"nostamp": 1000.0})
    monkeypatch.setattr(run_swarm, "_now", lambda: 1030.0)
    proc = json.loads(run_swarm.status())["processes"][0]
    assert proc["elapsed_time"] == 30.0 and proc["progress_percentage"] == 0.0


def test_status_without_active_returns_last_three_finished(monkeypatch, tmp_path):
    class Box:
        roots = [tmp_path]

    monkeypatch.setattr(run_swarm, "FsSandbox", Box)
    monkeypatch.setattr(subagents, "_RUNS", {})
    (tmp_path / ".plan").mkdir()
    for i in range(4):
        plan = {"project": f"old{i}", "status": "completed", "started": "2026-01-01T10:00:00",
                "updated": f"2026-01-01T10:0{i + 1}:00", "steps": [{"status": "done"}], "queue": [], "report": f"r{i}.md"}
        (tmp_path / ".plan" / f"old{i}.json").write_text(json.dumps(plan), encoding="utf-8")
    dead = {"project": "dead", "status": "running", "started": "2026-01-01T10:00:00",
            "updated": "2026-01-01T10:00:30", "steps": [], "queue": [{"role": "researcher", "task": "x"}]}
    (tmp_path / ".plan" / "dead.json").write_text(json.dumps(dead), encoding="utf-8")
    out = json.loads(run_swarm.run({"action": "status"}))
    assert out["active_processes"] == 0
    assert [r["project_name"] for r in out["recent"]] == ["old3", "old2", "old1"]
    assert out["recent"][0]["status"] == "completed" and out["recent"][0]["elapsed_time"] == 240.0
    assert out["recent"][0]["progress_percentage"] == 100.0 and out["recent"][0]["report"] == "r3.md"


def test_run_swarm_logs_active_count_and_lists_status_action(monkeypatch):
    _patch(monkeypatch)
    player = FakePlayer()
    run_swarm.run({"goal": "g", "project_name": "swarm-count"}, player=player)
    assert "SYS: Swarm attivi: 1" in player.logs
    FakeSupervisor.gate.set()
    assert player.done.wait(WAIT)
    _join("swarm-count")
    assert "SYS: Swarm attivi: 0" in player.logs
    assert "'status'" in json.loads(run_swarm.run({"action": "nope"}))["error"]


def test_run_swarm_asks_the_ui_to_track_the_started_task(monkeypatch):
    _patch(monkeypatch)
    player = FakePlayer()
    tracked = []
    player.track_background_task = tracked.append
    assert json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-ui"}, player=player))["ok"]
    assert tracked == ["swarm-ui"]
    FakeSupervisor.gate.set()
    assert player.done.wait(WAIT)
    _join("swarm-ui")

    class BrokenUi(FakePlayer):
        def track_background_task(self, project):
            raise RuntimeError("no hud")

    FakeSupervisor.gate.set()
    assert json.loads(run_swarm.run({"goal": "g", "project_name": "swarm-ui2"}, player=BrokenUi()))["ok"]
    _join("swarm-ui2")


def test_status_include_recent_even_while_tasks_run(monkeypatch, tmp_path):
    class Box:
        roots = [tmp_path]

    monkeypatch.setattr(run_swarm, "FsSandbox", Box)
    monkeypatch.setattr(subagents, "_RUNS", {"busy": (PlanSupervisor(_plan(1, 1)), FakeThread())})
    (tmp_path / ".plan").mkdir()
    done = {"project": "fin", "status": "completed", "started": "2026-01-01T10:00:00",
            "updated": "2026-01-01T10:01:00", "steps": [{"status": "done"}], "queue": [], "report": "r.md"}
    (tmp_path / ".plan" / "fin.json").write_text(json.dumps(done), encoding="utf-8")
    assert "recent" not in json.loads(run_swarm.run({"action": "status"}))
    out = json.loads(run_swarm.run({"action": "status", "include_recent": True}))
    assert out["active_processes"] == 1 and out["recent"][0]["project_name"] == "fin"


def test_spoken_notification_is_delayed_and_task_is_no_longer_active_meanwhile(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setattr(run_swarm, "NOTIFY_DELAY_S", 0.3)
    FakeSupervisor.gate.set()
    marks: dict = {}

    class TimedPlayer(FakePlayer):
        def write_log(self, text):
            if "Swarm 'swarm-delay'" in text:
                marks["finished"] = time.monotonic()
                marks["active_then"] = [p for p, _ in run_swarm._active_runs()]

        def request_say(self, text):
            marks["said"] = time.monotonic()
            super().request_say(text)

    player = TimedPlayer()
    run_swarm.run({"goal": "g", "project_name": "swarm-delay"}, player=player)
    assert player.done.wait(WAIT)
    _join("swarm-delay")
    assert marks["said"] - marks["finished"] >= 0.3
    # The HUD poll sees the task as finished before the voice speaks.
    assert "swarm-delay" not in marks["active_then"]
    assert "swarm-delay" not in run_swarm._NOTIFYING


def test_plugin_say_injects_on_the_live_loop_thread_with_send_client_content(monkeypatch):
    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=loop.run_forever, daemon=True)
    runner.start()
    calls: list[tuple[str, str, int, bool]] = []

    async def fake_send(live, method, **payload):
        calls.append((method, payload["turns"]["parts"][0]["text"], threading.get_ident(), payload["turn_complete"]))
        return True

    monkeypatch.setattr(main.JarvisLive, "_send_live", staticmethod(fake_send))
    live = SimpleNamespace(_loop=loop, session=object())
    try:
        start = time.monotonic()
        main.JarvisLive.plugin_say(live, "uno")
        main.JarvisLive.plugin_say(live, "due")
        assert time.monotonic() - start < 0.2  # the caller thread is never blocked
        deadline = time.monotonic() + WAIT
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert [(m, t, done) for m, t, _, done in calls] == [
            ("send_client_content", "uno", True),
            ("send_client_content", "due", True),
        ]
        assert {ident for *_, ident, _ in calls} == {runner.ident}  # always on the Live loop thread
        main.JarvisLive.plugin_say(SimpleNamespace(_loop=None, session=None), "ignored")  # no session: no-op
    finally:
        loop.call_soon_threadsafe(loop.stop)
        runner.join(WAIT)
        loop.close()


def test_swarm_policy_forces_the_tool_call_and_the_claim_check_flags_missing_calls():
    assert "DEVI GENERARE LA CHIAMATA AL TOOL NEL TUO TURNO DI RISPOSTA" in main.SWARM_POLICY
    claim = "Certo, ho avviato il task in background."
    assert main.swarm_claim_without_call("usa il supervisore per cercare X", claim, set())
    assert main.swarm_claim_without_call("fai tre ricerche in parallelo", claim, {"web_search"})
    assert not main.swarm_claim_without_call("usa il supervisore per cercare X", claim, {"run_swarm"})
    assert not main.swarm_claim_without_call("che ore sono", claim, set())
    assert not main.swarm_claim_without_call("usa il supervisore", "Cosa devo cercare?", set())


def test_plugin_say_drops_chrome_ban_failures_before_touching_the_audio_loop():
    class ExplodingLoop:
        def __getattr__(self, name):
            raise AssertionError("the Live loop must not be used")

    live = SimpleNamespace(_loop=ExplodingLoop(), session=object())
    main.JarvisLive.plugin_say(live, "task terminato (Chrome usage is banned in this task)")


def test_plugin_say_serializes_simultaneous_notices_with_a_gap(monkeypatch):
    loop = asyncio.new_event_loop()
    runner = threading.Thread(target=loop.run_forever, daemon=True)
    runner.start()
    monkeypatch.setattr(main, "PLUGIN_SAY_GAP_S", 0.2)
    state = {"active": 0, "peak": 0}
    spans: list[tuple[str, float, float]] = []

    async def fake_send(live, method, **payload):
        state["active"] += 1
        state["peak"] = max(state["peak"], state["active"])
        begin = time.monotonic()
        await asyncio.sleep(0.05)  # a send that yields to the loop: unserialized notices would overlap here
        state["active"] -= 1
        spans.append((payload["turns"]["parts"][0]["text"], begin, time.monotonic()))
        return True

    monkeypatch.setattr(main.JarvisLive, "_send_live", staticmethod(fake_send))
    live = SimpleNamespace(_loop=loop, session=object())
    try:
        threads = [threading.Thread(target=main.JarvisLive.plugin_say, args=(live, f"n{i}")) for i in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(WAIT)
        deadline = time.monotonic() + WAIT
        while len(spans) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert len(spans) == 3 and state["peak"] == 1
        spans.sort(key=lambda s: s[1])
        for (_, _, end), (_, start, _) in zip(spans, spans[1:]):
            assert start - end >= 0.18  # PLUGIN_SAY_GAP_S between consecutive notices
    finally:
        loop.call_soon_threadsafe(loop.stop)
        runner.join(WAIT)
        loop.close()


def test_parallel_action_starts_one_background_swarm_and_tracks_it(monkeypatch):
    _patch(monkeypatch)
    player = FakePlayer()
    tracked = []
    player.track_background_task = tracked.append
    out = json.loads(run_swarm.run({
        "action": "parallel", "goal": "analizza 3 coin", "project_name": "swarm-par", "max_model_calls": 30,
        "tasks": [{"role": "researcher", "task": "BTC"}, {"role": "writer", "task": "ETH"}, "SOL"],
    }, player=player))
    assert out["ok"] and out["tasks"] == 3 and "3 task in parallelo" in out["message"]
    assert subagents._RUNS["swarm-par"][1].is_alive() and tracked == ["swarm-par"]

    FakeSupervisor.gate.set()
    assert player.done.wait(WAIT)
    _join("swarm-par")
    call = FakeSupervisor.calls[0]
    assert call["tasks"] == [{"role": "researcher", "task": "BTC"}, {"role": "implementer", "task": "ETH"},
                             {"role": "researcher", "task": "SOL"}]  # 'writer' mapped, bare string defaults
    assert call["max_model_calls"] == 30
    assert "final_report.md" in player.said[0]


def test_parallel_action_rejects_bad_tasks_before_starting(monkeypatch):
    _patch(monkeypatch)
    for tasks in ([], [{"role": "browser", "task": "x"}], [{"role": "researcher"}]):
        out = json.loads(run_swarm.run({"action": "parallel", "goal": "g", "project_name": "swarm-badpar", "tasks": tasks}))
        assert not out["ok"] and "browser" not in out["available"]
    assert "swarm-badpar" not in subagents._RUNS and not FakeSupervisor.calls
    # Without a goal, the task list itself becomes the goal.
    FakeSupervisor.gate.set()
    player = FakePlayer()
    assert json.loads(run_swarm.run({"action": "parallel", "project_name": "swarm-nogoal", "tasks": ["BTC", "ETH"]}, player=player))["ok"]
    assert player.done.wait(WAIT)
    _join("swarm-nogoal")
    assert FakeSupervisor.calls[0]["goal"] == "BTC; ETH"


def test_status_reports_combined_progress_and_each_parallel_thread(monkeypatch):
    tasks = [{"index": 1, "role": "researcher", "task": "BTC", "status": "done"},
             {"index": 2, "role": "researcher", "task": "ETH", "status": "running"},
             {"index": 3, "role": "researcher", "task": "SOL", "status": "running"}]
    plan = {"project": "par", "status": "running", "started": "2026-01-01T10:00:00",
            "steps": [{"role": "researcher", "task": "BTC", "status": "done"}],
            "queue": [{"role": "researcher", "task": "ETH", "pindex": 2}, {"role": "researcher", "task": "SOL", "pindex": 3},
                      {"role": "architect", "task": "synthesizer", "synth": True}],
            "parallel": {"tasks": tasks, "final_report": ""}}
    monkeypatch.setattr(subagents, "_RUNS", {"par": (PlanSupervisor(plan), FakeThread())})
    monkeypatch.setattr(run_swarm, "_now", lambda: run_swarm._stamp("2026-01-01T10:00:30"))
    proc = json.loads(run_swarm.status())["processes"][0]
    assert proc["progress_percentage"] == 25.0 and proc["elapsed_time"] == 30.0
    assert proc["parallel"]["finished"] == 1 and proc["parallel"]["total"] == 3 and proc["parallel"]["running"] == 2
    assert [t["status"] for t in proc["parallel"]["tasks"]] == ["done", "running", "running"]
    assert proc["current_step"].startswith("1/3 completati - in corso: researcher: ETH")


def test_parallel_end_to_end_respects_the_semaphore_and_merges_the_results(monkeypatch, tmp_path):
    from plugins.fs_sandbox import FsSandbox as Box
    from tests.test_subagents import COINS, ParallelProvider

    provider = ParallelProvider()
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(subagents, "_LLM_SLOTS", threading.Semaphore(2))
    monkeypatch.setattr(subagents, "_default_memory", lambda: None)
    monkeypatch.setattr(run_swarm, "NOTIFY_DELAY_S", 0)

    class RealSupervisor(subagents.Supervisor):
        def __init__(self, memory=None, **kwargs):
            super().__init__(sandbox=Box(allowed_roots=[str(root)], config_path=tmp_path / "none.json"), config={},
                             provider_factory=lambda name, cfg, model=None: provider, **kwargs)

    monkeypatch.setattr(subagents, "Supervisor", RealSupervisor)
    player = FakePlayer()
    out = json.loads(run_swarm.run({"action": "parallel", "goal": "analizza 3 coin", "project_name": "swarm-e2e",
                                    "tasks": COINS}, player=player))
    assert out["ok"]
    assert player.done.wait(WAIT * 4)
    _join("swarm-e2e")
    assert provider.peak == 2 and provider.calls == 4
    final = next(root.glob("Projects/*_swarm-e2e/final_report.md")).read_text(encoding="utf-8")
    assert all(f"Findings about {c}" in final for c in ("BTC", "ETH", "SOL")) and "SYNTHESIS" in final
    assert "completato con successo" in player.said[0] and "final_report.md" in player.said[0]
