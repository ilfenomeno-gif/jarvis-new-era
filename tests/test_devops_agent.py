from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from actions.devops import fix_github_issue
from core.cancel_signal import CancelSignal, CommandCancelled
from core.coder_agent import ExecutionResult, SandboxError
from core.devops_agent import DevOpsAgent, _run_tests_in_sandbox
from core.tool_router import ToolRouter


def test_fix_issue_uses_clone_tests_commit_push_and_pr(monkeypatch):
    events = []
    issue = SimpleNamespace(
        title="Fix calculation", body="Correggere src/calc.py", labels=[SimpleNamespace(name="bug")],
        pull_request=None,
    )
    class Repo:
        def get_issue(self, number):
            events.append(("issue", number))
            return issue
        def create_pull(self, **kwargs):
            events.append(("pr", kwargs))
            return SimpleNamespace(html_url="https://github.com/acme/demo/pull/42")
    class Github:
        def get_repo(self, name):
            assert name == "acme/demo"
            return Repo()
    class Coder:
        def solve(self, problem, progress=None, verifier=None):
            assert "Fix calculation" in problem and "Correggere src/calc.py" in problem
            assert "return 1" in problem
            events.append(("generate",))
            code = "def answer():\n    return 2"
            assert verifier(code).returncode == 0
            return code
    agent = DevOpsAgent(token="fake-token", github=Github(), coder=Coder())
    def git(repo_path, *args, hooks, identity=None):
        events.append(tuple(args))
        if args[0] == "clone":
            clone = Path(args[-1])
            (clone / "src").mkdir(parents=True)
            (clone / "src" / "calc.py").write_text("def answer():\n    return 1\n", encoding="utf-8")
        if args[:2] == ("ls-files", "-z"):
            return "src/calc.py\0tests/test_calc.py\0"
        return ""
    def run_tests(checkout, tracked, target, progress):
        assert "return 2" in (checkout / "src" / "calc.py").read_text(encoding="utf-8")
        events.append(("tests",))
        return ExecutionResult(0, "", "")
    monkeypatch.setattr(agent, "_git", git)
    monkeypatch.setattr(agent, "_identity", lambda: ("Test User", "test@example.invalid"))
    monkeypatch.setattr("core.devops_agent._run_tests_in_sandbox", run_tests)
    assert agent.fix_issue("acme/demo", 42) == "https://github.com/acme/demo/pull/42"
    names = [event[0] for event in events]
    assert names.index("issue") < names.index("generate") < names.index("tests")
    assert names.index("tests") < names.index("checkout") < names.index("add")
    assert names.index("add") < names.index("commit") < names.index("push") < names.index("pr")
    pr = events[-1][1]
    assert pr["head"] == "fix/issue-42" and pr["base"] == "main" and "Closes #42" in pr["body"]


def test_failed_tests_do_not_push_or_open_pr(monkeypatch):
    issue = SimpleNamespace(title="Bug", body="app.py", labels=[], pull_request=None)
    repo = SimpleNamespace(get_issue=lambda _: issue, create_pull=lambda **_: pytest.fail("PR created"))
    agent = DevOpsAgent(token="fake", github=SimpleNamespace(get_repo=lambda _: repo),
                        coder=SimpleNamespace(solve=lambda *_, verifier, **__: verifier("print(2)")))
    calls = []
    def git(root, *args, hooks):
        calls.append(args[0])
        if args[0] == "clone":
            destination = Path(args[-1])
            destination.mkdir()
            (destination / "app.py").write_text("print(1)", encoding="utf-8")
        return "app.py\0test_app.py\0" if args[0] == "ls-files" else ""
    monkeypatch.setattr(agent, "_git", git)
    def fail(*_args):
        raise SandboxError("Test non superati")
    monkeypatch.setattr("core.devops_agent._run_tests_in_sandbox", fail)
    with pytest.raises(SandboxError, match="non superati"):
        agent.fix_issue("acme/demo", 1)
    assert "checkout" not in calls and "push" not in calls


def test_docker_test_failure_and_missing_pytest_are_not_success(monkeypatch, tmp_path):
    (tmp_path / "test_app.py").write_text("def test_value(): assert True", encoding="utf-8")
    class FakeSandbox:
        def __init__(self, **kwargs):
            pass
        def run(self, _script):
            return ExecutionResult(1, "", "No module named pytest")
    monkeypatch.setattr("core.devops_agent.DockerSandbox", FakeSandbox)
    with pytest.raises(SandboxError, match="deve contenere pytest"):
        _run_tests_in_sandbox(tmp_path, ["test_app.py"], "test_app.py")


@pytest.mark.parametrize("repo", ["../demo", "acme/demo/other", "https://github.com/acme/demo", "-a/demo"])
def test_invalid_repository_rejected(repo):
    agent = DevOpsAgent(token="fake", github=SimpleNamespace(), coder=SimpleNamespace())
    with pytest.raises(ValueError):
        agent.analyze_issue(repo, 1)


def test_git_credentials_are_not_in_command_or_error(monkeypatch, tmp_path):
    agent = DevOpsAgent(token="fake-secret", github=SimpleNamespace(), coder=SimpleNamespace())
    def run(command, **kwargs):
        assert all("fake-secret" not in part for part in command)
        assert kwargs["env"]["GIT_CONFIG_VALUE_0"] == "Authorization: Bearer fake-secret"
        raise subprocess.CalledProcessError(1, command, stderr="failure fake-secret")
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError) as error:
        agent._git(tmp_path, "push", "origin", "fix/issue-1", hooks=tmp_path)
    assert "fake-secret" not in str(error.value)


def test_oauth_client_secret_is_not_treated_as_access_token(monkeypatch):
    from core import devops_agent, jarvis_runtime

    monkeypatch.setattr(devops_agent, "load_env_file", lambda _: 0)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("JARVIS_GITHUB_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(jarvis_runtime, "get_runtime", lambda: SimpleNamespace(
        connectors=SimpleNamespace(access_token=lambda _: None),
    ))
    with pytest.raises(RuntimeError, match="non un access token"):
        devops_agent._token()


def test_existing_remote_branch_is_never_overwritten(monkeypatch, tmp_path):
    (tmp_path / "app.py").write_text("print(1)", encoding="utf-8")
    agent = DevOpsAgent(token="fake", github=SimpleNamespace(), coder=SimpleNamespace())
    calls = []
    def git(_root, *args, hooks, identity=None):
        calls.append(args[0])
        return "existing branch" if args[0] == "ls-remote" else ""
    monkeypatch.setattr(agent, "_git", git)
    monkeypatch.setattr(agent, "_identity", lambda: ("Test User", "test@example.invalid"))
    with pytest.raises(RuntimeError, match="esiste già"):
        agent.create_and_push_branch(tmp_path, "fix/issue-1", ["app.py"], "fix")
    assert calls == ["diff", "ls-remote"]


def test_action_and_voice_router_are_opt_in(monkeypatch):
    phrase = "Jarvis, fixa la issue 1 del repository acme/demo"
    declarations = [{"name": "fix_github_issue"}]
    monkeypatch.delenv("JARVIS_MULTI_AGENT", raising=False)
    assert not ToolRouter().select_for_request(phrase, declarations)
    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    assert ToolRouter().select_for_request(phrase, declarations) == declarations
    with pytest.raises(PermissionError, match="conferma"):
        fix_github_issue({"repo_name": "acme/demo", "issue_number": 1})


def test_registered_devops_action_propagates_cooperative_cancellation(monkeypatch):
    from core import devops_agent

    signal = CancelSignal()
    signal.cancel("watchdog timeout")

    class FakeAgent:
        def __init__(self):
            pass

        def fix_issue(self, _repo, _number, *, progress, cancel_signal):
            assert callable(progress)
            assert cancel_signal is signal
            raise CommandCancelled("watchdog timeout")

    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setattr(devops_agent, "DevOpsAgent", FakeAgent)
    result = fix_github_issue(
        {"repo_name": "acme/demo", "issue_number": 1, "confirmed": True},
        cancel_signal=signal,
    )
    assert result == "Correzione DevOps annullata per timeout."


def test_registered_action_reports_pull_request_after_confirmation(monkeypatch):
    # Isolated DevOps test exercises confirmed=True dispatch without keyed HUD approval.
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    from core import devops_agent
    from core.action_loader import discover_actions

    calls = []
    class FakeAgent:
        def fix_issue(self, repo, number, progress):
            calls.append((repo, number))
            return "https://github.com/acme/demo/pull/42"
    monkeypatch.setenv("JARVIS_MULTI_AGENT", "1")
    monkeypatch.setattr(devops_agent, "DevOpsAgent", FakeAgent)
    registry = discover_actions(Path(__file__).resolve().parents[1] / "actions", logger=lambda _: None)
    assert registry.risk_class("fix_github_issue") == "destructive"
    assert "confirmation" in registry.run("fix_github_issue", {"repo_name": "acme/demo", "issue_number": 42})
    assert not calls
    result = registry.run("fix_github_issue", {"repo_name": "acme/demo", "issue_number": 42, "confirmed": True})
    assert "issue 42" in result and "https://github.com/acme/demo/pull/42" in result
    assert calls == [("acme/demo", 42)]


def test_task_runner_cannot_bypass_voice_confirmation():
    from core.task_runner import TaskRunner

    runner = TaskRunner(SimpleNamespace(has=lambda _: True))
    with pytest.raises(ValueError, match="not allowed"):
        runner._one({"tool": "fix_github_issue", "args": {}})


def test_live_requires_real_confirmation_before_calling_action(monkeypatch):
    import main

    calls, messages = [], []
    live = main.JarvisLive.__new__(main.JarvisLive)
    live.ui = SimpleNamespace(muted=False, set_state=lambda _: None, write_log=messages.append)
    live._hud = SimpleNamespace(push_chat=lambda *_: None)
    live._asst_name = "JARVIS"
    live._brain_router = SimpleNamespace(backend="local")
    live._last_user_text = "fixa la issue 1 del repository acme/demo"
    live._action_registry = SimpleNamespace(
        has=lambda _: True, run=lambda name, args, **_: calls.append(args.copy()) or "ok",
    )
    live._observe_pattern_tool_result = lambda *_: None
    monkeypatch.setattr(main, "require_policy_file", lambda: None)
    monkeypatch.setattr(main, "route_tool", lambda *_: None)
    args = {"repo_name": "acme/demo", "issue_number": 1, "confirmed": True}
    async def run():
        pending = await live._execute_tool(SimpleNamespace(id="a", name="fix_github_issue", args=args))
        assert pending.response["prompt"] == "Signore, sto per aprire una Pull Request sul repository acme/demo. Confermi?"
        assert not calls
        live._last_user_text = "sì, confermo"
        live._user_turn_id = 1
        await live._execute_tool(SimpleNamespace(id="b", name="fix_github_issue", args=args))
        assert calls == [args]
    asyncio.run(run())


def test_stale_affirmative_cannot_confirm_new_issue(monkeypatch):
    import main

    calls = []
    live = main.JarvisLive.__new__(main.JarvisLive)
    live.ui = SimpleNamespace(muted=False, set_state=lambda _: None, write_log=lambda _: None)
    live._hud = SimpleNamespace(push_chat=lambda *_: None)
    live._brain_router = SimpleNamespace(backend="local")
    live._last_user_text = "sì, confermo"
    live._user_turn_id = 5
    live._action_registry = SimpleNamespace(has=lambda _: True, run=lambda *a, **k: calls.append(a))
    monkeypatch.setattr(main, "require_policy_file", lambda: None)
    monkeypatch.setattr(main, "route_tool", lambda *_: None)
    async def run():
        call = SimpleNamespace(id="a", name="fix_github_issue",
                               args={"repo_name": "acme/demo", "issue_number": 1})
        await live._execute_tool(call)
        await live._execute_tool(call)
        assert not calls
    asyncio.run(run())


def test_cloud_voice_confirmation_is_bound_to_a_later_transcript(monkeypatch):
    import core.voice_transport
    import main

    calls = []
    args = {"repo_name": "acme/demo", "issue_number": 1, "confirmed": True}
    fc = SimpleNamespace(id="1", name="fix_github_issue", args=args)
    def content(text=None, *, finished=False, turn_complete=False):
        return SimpleNamespace(
            input_transcription=SimpleNamespace(text=text, finished=finished) if text else None,
            output_transcription=None, turn_complete=turn_complete,
        )
    def response(content_value=None, tool=None):
        return SimpleNamespace(server_content=content_value, tool_call=tool, session_resumption_update=None)
    responses = [
        response(content("fixa la issue 1", finished=True)),
        response(tool=SimpleNamespace(function_calls=[fc])),
        response(content(turn_complete=True)),
        response(content("sì, confermo", finished=True)),
        response(tool=SimpleNamespace(function_calls=[fc])),
    ]
    class Session:
        async def receive(self):
            for item in responses:
                yield item
            raise asyncio.CancelledError
        async def send_tool_response(self, *, function_responses):
            calls.append(function_responses[0].response)
    live = main.JarvisLive.__new__(main.JarvisLive)
    live.ui = SimpleNamespace(muted=False, set_state=lambda _: None, write_log=lambda _: None)
    live._hud = SimpleNamespace(push_chat=lambda *_: None, say=lambda *_args, **_kw: None)
    live.session = Session()
    live._brain_router = SimpleNamespace(backend="cloud")
    live._asst_name = "JARVIS"
    live._last_user_text = ""
    live._user_turn_id = 0
    live._action_registry = SimpleNamespace(has=lambda _: True, run=lambda *a, **k: "completed")
    live._execute_voice_tool_or_error = live._execute_tool
    live._tools_used = set()
    live._set_task_idle = lambda _: None
    live._observe_pattern_feedback = lambda _: None
    live._observe_pattern_tool_result = lambda *_: None
    live._route_voice_transcript = lambda _: False
    live._wake_word_gate = None
    live._turn_done_event = None
    live._interrupted = False
    live._local_pending_confirmation = None
    live._context_engine = None
    live._recent_user_texts = []
    live._session_log = []
    live._dashboard = None
    live._pending_vision = None
    live._vision_close_pending = False
    monkeypatch.setattr(core.voice_transport, "live_audio_data", lambda _: b"")
    monkeypatch.setattr(main, "require_policy_file", lambda: None)
    monkeypatch.setattr(main, "route_tool", lambda *_: None)
    async def run():
        with pytest.raises(asyncio.CancelledError):
            await live._receive_audio()
    asyncio.run(run())
    assert calls[0]["result"] == "Ask the user for explicit confirmation"
    assert calls[1]["result"] == "completed"
