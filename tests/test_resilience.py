"""Resilience: provider chain, tool fallbacks, failed_partial, degraded synthesis, checkpoint/resume, key self-healing."""

import json

import pytest

from core import env_secrets
from plugins import _agent_llm, run_swarm, subagents
from plugins.fs_sandbox import FsSandbox
from plugins.synthesizer import corrective_actions, render_degraded_report

from test_subagents import COINS, ParallelProvider, call, make, make_parallel, project_dir


class Named:
    def __init__(self, name, reply=None, error=None):
        self.name, self.reply, self.error, self.calls = name, reply, error, 0
        self.available = True

    def chat(self, messages, max_tokens=2048):
        self.calls += 1
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(env_secrets, "project_env_path", lambda: tmp_path / "project.env")
    for key in ("TAVILY_API_KEY", "BRAVE_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)


# -- provider fallback chain ----------------------------------------------------------------

def test_chain_moves_to_the_next_provider_on_failure():
    first = Named("ollama", error=_agent_llm.ProviderError("HTTP 503"))
    second = Named("deepseek", reply="ok")
    chain = _agent_llm.FallbackChat([first, second])
    assert chain.chat([]) == "ok"
    assert chain.last_used == "deepseek" and chain.skipped == ["HTTP 503"]


def test_chain_raises_all_providers_failed_when_everyone_fails():
    chain = _agent_llm.FallbackChat([Named("a", error=_agent_llm.ProviderError("quota")), Named("b", error=OSError("timeout"))])
    with pytest.raises(_agent_llm.AllProvidersFailed) as info:
        chain.chat([])
    assert len(info.value.failures) == 2 and isinstance(info.value, _agent_llm.ProviderError)


def test_provider_for_role_builds_a_chain_only_when_configured():
    built = {n: Named(n, reply=n) for n in ("ollama", "deepseek", "gemini")}
    factory = lambda name, cfg, model=None: built.get(name)  # noqa: E731 - openrouter has no key: skipped
    cfg = {"default_provider": "deepseek", "provider_chain": ["ollama", "deepseek", "gemini", "openrouter"]}
    chain = _agent_llm.provider_for_role("researcher", cfg, factory)
    assert isinstance(chain, _agent_llm.FallbackChat)
    assert [p.name for p in chain.providers] == ["deepseek", "ollama", "gemini"]  # the role's provider goes first
    single = _agent_llm.provider_for_role("researcher", {"default_provider": "deepseek"}, factory)
    assert single is built["deepseek"]


def test_all_providers_failing_puts_the_task_in_degraded_mode(tmp_path):
    chain = _agent_llm.FallbackChat([Named("a", error=_agent_llm.ProviderError("503"))])
    root = tmp_path / "workspace"
    root.mkdir()
    sup = subagents.Supervisor(sandbox=FsSandbox(allowed_roots=[str(root)], config_path=tmp_path / "n.json"), config={},
                               provider_factory=lambda name, cfg, model=None: chain, max_retries=2)
    out = sup.delegate("researcher", "task", project="deg")
    assert not out["ok"] and out["degraded"]


# -- tool fallback chain ----------------------------------------------------------------------

class Chrome:
    def read_active_page(self, page_index=None):
        return {"ok": False, "error": "Chrome not reachable on port 9222"}


class Web:
    def __init__(self, fetch_ok=True, search_ok=True):
        self.fetch_ok, self.search_ok, self.log = fetch_ok, search_ok, []

    def fetch(self, url, max_chars=8000):
        self.log.append(("fetch", url))
        if not self.fetch_ok:
            return {"ok": False, "error": "HTTP 500"}
        return {"ok": True, "url": url, "content": "page text"}

    def search(self, query, n=5, topic="general"):
        self.log.append(("search", query))
        if not self.search_ok:
            return {"ok": False, "error": "not configured: set TAVILY_API_KEY"}
        return {"ok": True, "results": [{"title": "T", "url": "https://e.com/a"}]}


def test_tool_fallbacks_are_declared_for_the_critical_tools():
    assert subagents.TOOL_FALLBACKS["chrome_reader.read_active_page"] == ("web_research.fetch", "web_research.search")


def test_chrome_failure_falls_back_to_fetch_then_search(tmp_path):
    web = Web()
    sup, _, _ = make(tmp_path, [call("chrome_reader.read_active_page"), "done"], web=web, chrome=Chrome())
    out = sup.delegate("researcher", "leggi https://example.com/x", project="fb1")
    assert out["ok"] and web.log == [("fetch", "https://example.com/x")]

    web2 = Web(fetch_ok=False)
    (tmp_path / "b").mkdir()
    sup, _, _ = make(tmp_path / "b", [call("chrome_reader.read_active_page"), "done"], web=web2, chrome=Chrome())
    out = sup.delegate("researcher", "leggi https://example.com/x", project="fb2")
    assert [k for k, _ in web2.log] == ["fetch", "search"] and out["ok"]


def test_every_source_failing_marks_the_answer_as_unverified(tmp_path):
    web = Web(fetch_ok=False, search_ok=False)
    sup, _, _ = make(tmp_path, [call("chrome_reader.read_active_page"), "Bitcoin is a cryptocurrency"], web=web, chrome=Chrome())
    out = sup.delegate("researcher", "leggi https://example.com/x", project="fb3")
    assert out["output"].startswith("**FONTE NON VERIFICATA**") or "FONTE NON VERIFICATA" in out["output"]


def test_a_chrome_ban_is_not_bypassed_by_the_fallback(tmp_path):
    class Banned:
        def read_active_page(self, page_index=None):
            return {"ok": False, "error": "Chrome usage is banned in this task"}

    web = Web()
    sup, _, _ = make(tmp_path, [call("chrome_reader.read_active_page"), "done"], web=web, chrome=Banned())
    sup.delegate("researcher", "leggi https://example.com/x", project="fb4")
    assert web.log == []


# -- step retries and failed_partial -----------------------------------------------------------

def test_step_failing_after_retries_is_failed_partial_and_the_run_continues(tmp_path):
    sup, _, root = make(tmp_path, [
        call("fs_sandbox.write_file", path="a.md", content="A"), "wrote a",     # step 1 ok
        "no tool at all", "still no tool",                                    # step 2 fails (initial + 1 retry)
        "## Findings\nfine",                                                  # step 3 ok
    ], max_retries=1)
    out = sup.start("goal", "partial", steps=[
        {"role": "implementer", "task": "write a"}, {"role": "implementer", "task": "write b"},
        {"role": "researcher", "task": "summarize"},
    ])
    plan = sup.load_plan("partial")
    statuses = [s["status"] for s in plan["steps"]]
    assert "failed_partial" in statuses and statuses[-1] == "done"
    assert out["status"] == "failed" and "failed_partial" in out["reason"]
    assert (project_dir(root, "partial") / "final_report.md").exists()  # a failed run still leaves a useful file
    assert out["final_report"]


# -- degraded synthesis -------------------------------------------------------------------------

def test_all_parallel_failures_produce_a_static_report_with_corrective_actions(tmp_path):
    provider = ParallelProvider(hold=0, error_on={"BTC", "ETH", "SOL"})
    sup, root = make_parallel(tmp_path, provider, max_retries=0)
    out = sup.start_parallel("analizza", "allbad", COINS)
    assert out["final_report"] and out["status"] == "failed"
    text = (project_dir(root, "allbad") / "final_report.md").read_text(encoding="utf-8")
    assert "degraded" in text and "Suggested actions" in text


def test_synthesis_model_failure_concatenates_the_tmp_files_with_a_separator(tmp_path):
    class SynthDown(ParallelProvider):
        def chat(self, messages, max_tokens=2048):
            if "PARTIAL RESULTS" in messages[-1]["content"]:
                raise _agent_llm.ProviderError("synth model down")
            return super().chat(messages, max_tokens)

    sup, root = make_parallel(tmp_path, SynthDown(hold=0), max_retries=0)
    out = sup.start_parallel("analizza", "nosynth", COINS)
    text = (project_dir(root, "nosynth") / "final_report.md").read_text(encoding="utf-8")
    assert out["ok"] and text.count("\n---\n") >= 2
    assert all(f"Findings about {c['task']}" in text for c in COINS)


def test_corrective_actions_map_errors_to_concrete_steps():
    actions = " ".join(corrective_actions(["not configured: set TAVILY_API_KEY", "Chrome not reachable on port 9222"]))
    assert "TAVILY_API_KEY" in actions and "--remote-debugging-port=9222" in actions


def test_degraded_report_keeps_partial_results():
    text = render_degraded_report("p", "g", [
        {"label": "Step 1", "status": "done", "output": "kept output"},
        {"label": "Step 2", "status": "failed_partial", "detail": "boom"},
    ])
    assert "kept output" in text and "Step 2 fallito: boom" in text


# -- checkpoint, orphan detection and resume --------------------------------------------------

def test_every_finished_step_writes_a_checkpoint(tmp_path):
    sup, _, root = make(tmp_path, ["one", "two"])
    sup.start("goal", "ckpt", steps=[{"role": "researcher", "task": "a"}, {"role": "researcher", "task": "b"}])
    plan = json.loads((root / ".plan" / "ckpt.json").read_text(encoding="utf-8"))
    assert plan["checkpoint"]["steps_done"] == 2 and plan["checkpoint"]["queue_left"] == 0


def _orphan_plan(root, project="crashed"):
    plan_dir = root / ".plan"
    plan_dir.mkdir(exist_ok=True)
    plan = {"project": project, "goal": "recover me", "status": "running", "updated": "2026-01-01T00:00:00+00:00",
            "steps": [], "queue": [{"role": "researcher", "task": "summarize"}], "folder": f"Projects/2026-01-01_{project}"}
    (plan_dir / f"{project}.json").write_text(json.dumps(plan), encoding="utf-8")


def test_status_reports_orphaned_running_plans_and_proposes_resume(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    _orphan_plan(root)
    monkeypatch.setattr(run_swarm, "FsSandbox", lambda: FsSandbox(allowed_roots=[str(root)], config_path=tmp_path / "n.json"))
    out = json.loads(run_swarm.status())
    assert [o["project_name"] for o in out["orphaned"]] == ["crashed"]
    assert "action='resume'" in out["orphaned"][0]["resume_hint"] and "resume" in out["message"]


def test_resume_continues_an_orphaned_sequential_plan(tmp_path):
    sup, _, root = make(tmp_path, ["## Findings\nrecovered"])
    _orphan_plan(root)
    out = sup.resume("crashed")
    assert out["ok"] and out["status"] == "completed"
    assert sup.load_plan("crashed")["steps"][0]["status"] == "done"


def test_resume_of_a_parallel_plan_only_reruns_the_unfinished_tasks(tmp_path):
    first = ParallelProvider(hold=0, error_on={"ETH"})
    sup, root = make_parallel(tmp_path, first, max_retries=0)

    def crash(*args, **kwargs):  # the process dies right after the threads finished: plan "running", .tmp intact
        raise MemoryError("simulated OOM")

    sup._finish_parallel = crash
    with pytest.raises(MemoryError):
        sup.start_parallel("analizza", "par", COINS)
    assert sup.load_plan("par")["status"] == "running"
    second = ParallelProvider(hold=0)
    sup2 = subagents.Supervisor(sandbox=sup.sandbox, config={}, provider_factory=lambda n, c, model=None: second, max_retries=0)
    done = sup2.resume("par")
    assert done["status"] == "completed" and done["ok"]
    assert second.calls == 2  # ETH again + the synthesis; BTC and SOL are not repeated


def test_run_swarm_resume_requires_a_known_project(tmp_path, monkeypatch):
    out = json.loads(run_swarm.run({"action": "resume", "project_name": "does-not-exist-xyz"}))
    assert out["ok"] is False


# -- self-healing of missing keys ---------------------------------------------------------------

def test_env_lookup_order_and_base64_storage(tmp_path, monkeypatch):
    assert env_secrets.find_key("TAVILY_API_KEY") is None
    monkeypatch.setenv("TAVILY_API_KEY", "from-env")
    assert env_secrets.find_key("TAVILY_API_KEY") == ("from-env", "environment")
    (tmp_path / "project.env").write_text("TAVILY_API_KEY=from-project\n", encoding="utf-8")
    assert env_secrets.find_key("TAVILY_API_KEY") == ("from-project", ".env")
    path = env_secrets.save_key("TAVILY_API_KEY", "s3cret")
    assert "s3cret" not in path.read_text(encoding="utf-8") and "b64:" in path.read_text(encoding="utf-8")
    assert env_secrets.find_key("TAVILY_API_KEY") == ("s3cret", "~/.jarvis/env")


@pytest.mark.parametrize("error,expected", [
    ("not configured: set TAVILY_API_KEY", "TAVILY_API_KEY"),
    ("Brave search is disabled: BRAVE_API_KEY missing", "BRAVE_API_KEY"),
    ("HTTP 500", None),
])
def test_missing_key_detection(error, expected):
    assert env_secrets.missing_key_in(error) == expected


def test_missing_key_is_healed_from_the_env_file_and_the_call_retried(tmp_path):
    class KeyedWeb(Web):
        def search(self, query, n=5, topic="general"):
            import os
            if not os.environ.get("TAVILY_API_KEY"):
                return {"ok": False, "error": "not configured: set TAVILY_API_KEY"}
            return {"ok": True, "results": [{"title": "T", "url": "https://e.com/a"}]}

    env_secrets.user_env_path().parent.mkdir(parents=True)
    env_secrets.user_env_path().write_text("TAVILY_API_KEY=abc\n", encoding="utf-8")
    sup, _, _ = make(tmp_path, [call("web_research.search", query="x"), "found"], web=KeyedWeb())
    out = sup.delegate("researcher", "t", project="heal")
    assert out["ok"] and "https://e.com/a" in out["sources"]


def test_unfindable_key_asks_the_user_once_by_voice(tmp_path):
    asked = []
    web = Web(search_ok=False)
    sup, _, _ = make(tmp_path, [call("web_research.search", query="x"), call("web_research.search", query="y"), "done"], web=web)
    sup.on_missing_key = lambda key, message: asked.append((key, message))
    sup.delegate("researcher", "t", project="ask")
    assert len(asked) == 1 and asked[0][0] == "TAVILY_API_KEY"
    assert asked[0][1] == "Signore, per completare questa ricerca mi serve la chiave Tavily. Vuoi fornirla?"
    assert sup.load_plan("ask")["needs_config"] == ["TAVILY_API_KEY"]


def test_run_swarm_voice_callback_speaks_and_logs():
    spoken, logged = [], []

    class Player:
        request_say = staticmethod(spoken.append)
        write_log = staticmethod(logged.append)

    run_swarm._speak_missing_key(Player())("TAVILY_API_KEY", "Signore, serve la chiave")
    assert spoken == ["Signore, serve la chiave"] and logged
