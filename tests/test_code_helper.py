import subprocess
from types import SimpleNamespace

import pytest

from actions import code_helper as helper
from core.coder_agent import ExecutionResult, OVERLOADED_MESSAGE

PHRASE = "scrivi ed esegui uno script Python che calcola i numeri primi fino a 100"
CODE = "print([n for n in range(2, 101) if all(n % d for d in range(2, n))])"


class ScriptedGemini:
    """Returns/raises the scripted outcomes in order; the last one repeats."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate_content(self, _prompt):
        outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr("core.coder_agent.time.sleep", recorded.append)
    return recorded


@pytest.fixture
def sandboxed_files(monkeypatch, tmp_path):
    saved, runs = [], []
    target = tmp_path / "primes.py"
    monkeypatch.setattr(helper, "_resolve_save_path", lambda *_: target)
    monkeypatch.setattr(helper, "_save_file", lambda path, content: saved.append(content) or "saved")
    monkeypatch.setattr(helper, "_run_file", lambda *a: runs.append(a) or "Output:\n[2, 3, 5]")
    return SimpleNamespace(saved=saved, runs=runs)


def test_auto_build_retries_generation_and_runs_only_in_sandbox(monkeypatch, sleeps, sandboxed_files):
    gemini = ScriptedGemini(RuntimeError("503 UNAVAILABLE"), CODE)
    sandbox_runs = []
    monkeypatch.setattr(helper, "_get_gemini", lambda *_: gemini)
    monkeypatch.setattr(
        helper,
        "_run_in_sandbox",
        lambda code, timeout: sandbox_runs.append((code, timeout)) or ExecutionResult(0, "[2, 3, 5]", ""),
    )

    result = helper.code_helper({"action": "auto", "description": PHRASE})

    assert result.startswith("Build complete")
    assert sandbox_runs == [(CODE, 30)]
    assert sandboxed_files.runs == []
    assert sleeps == [1]
    assert gemini.calls == 2


def test_persistent_503_stops_with_clean_message_and_bounded_calls(monkeypatch, sleeps, sandboxed_files):
    gemini = ScriptedGemini(RuntimeError("503 UNAVAILABLE"))
    monkeypatch.setattr(helper, "_get_gemini", lambda *_: gemini)

    result = helper.code_helper({"action": "auto", "description": PHRASE})

    assert result == OVERLOADED_MESSAGE
    assert gemini.calls == helper.TRANSIENT_RETRIES + 1
    assert sleeps == [1, 2]
    assert sandboxed_files.saved == [] and sandboxed_files.runs == []


def test_write_reports_that_nothing_was_executed(monkeypatch, sleeps, sandboxed_files):
    gemini = ScriptedGemini(CODE)
    monkeypatch.setattr(helper, "_get_gemini", lambda *_: gemini)

    result = helper.code_helper({"action": "write", "description": PHRASE})

    assert result.startswith("Code written. Not executed")
    assert sandboxed_files.saved == [CODE]
    assert sandboxed_files.runs == []


def test_non_transient_classification_error_keeps_structural_fallback(monkeypatch, sleeps, sandboxed_files):
    gemini = ScriptedGemini(RuntimeError("bad key"), CODE)
    monkeypatch.setattr(helper, "_get_gemini", lambda *_: gemini)

    result = helper.code_helper({"action": "auto", "description": "scrivi uno script Python"})

    assert result.startswith("Code written. Not executed")
    assert sleeps == []


def test_write_with_persistent_overload_returns_clean_message(monkeypatch, sleeps, sandboxed_files):
    gemini = ScriptedGemini(RuntimeError("429 RESOURCE_EXHAUSTED"))
    monkeypatch.setattr(helper, "_get_gemini", lambda *_: gemini)

    assert helper.code_helper({"action": "write", "description": PHRASE}) == OVERLOADED_MESSAGE
    assert sandboxed_files.saved == []


def test_inline_code_is_never_run_on_the_host(sandboxed_files):
    result = helper.code_helper({"action": "run", "code": CODE, "language": "python"})

    assert "Inline code cannot be run directly" in result
    assert sandboxed_files.runs == []


def test_sandbox_uses_restricted_local_fallback_when_docker_is_unavailable(monkeypatch):
    from core import coder_agent

    calls = []

    class UnavailableDockerSandbox:
        def __init__(self, timeout):
            calls.append(("docker", timeout))

        def run(self, code):
            calls.append(("docker-run", code))
            raise coder_agent.SandboxUnavailable("docker unavailable")

    class RestrictedLocalSandbox:
        def run(self, code):
            calls.append(("local", code))
            return coder_agent.ExecutionResult(0, "safe output", "")

    monkeypatch.setattr(coder_agent, "DockerSandbox", UnavailableDockerSandbox)
    monkeypatch.setattr(coder_agent, "LocalMathSandbox", RestrictedLocalSandbox)

    result = helper._run_in_sandbox(CODE, timeout=7)

    assert result == coder_agent.ExecutionResult(0, "safe output", "")
    assert calls == [
        ("docker", 7),
        ("docker-run", CODE),
        ("local", CODE),
    ]


def test_sandbox_nonzero_exit_with_stderr_is_not_success(monkeypatch, sandboxed_files):
    monkeypatch.setattr(helper, "_get_gemini", lambda: ScriptedGemini(CODE))
    monkeypatch.setattr(helper, "MAX_BUILD_ATTEMPTS", 1)
    monkeypatch.setattr(helper, "_run_in_sandbox", lambda *_: ExecutionResult(7, "", "oops"))
    monkeypatch.setattr(helper, "_fix_code", lambda *_: pytest.fail("no retry remains"))

    result = helper.code_helper({"action": "build", "description": "test"})

    assert "unable to build" in result.lower()
    assert "exit code 7" in result and "oops" in result
    assert sandboxed_files.runs == []


def test_sandbox_success_does_not_depend_on_output_words(monkeypatch, sandboxed_files):
    monkeypatch.setattr(helper, "_get_gemini", lambda: ScriptedGemini(CODE))
    monkeypatch.setattr(helper, "_run_in_sandbox", lambda *_: ExecutionResult(0, "no errors found", "notice"))
    monkeypatch.setattr(helper, "_fix_code", lambda *_: pytest.fail("successful program must not be retried"))

    result = helper.code_helper({"action": "build", "description": "test"})

    assert result.startswith("Build complete")
    assert "no errors found" in result and "notice" in result


def test_build_rejects_unsupported_arguments_before_generation(monkeypatch, sandboxed_files):
    monkeypatch.setattr(helper, "_get_gemini", lambda: pytest.fail("must not generate or save"))

    result = helper.code_helper({"action": "build", "description": "test", "args": ["arg"]})

    assert "arguments" in result.lower() and "not" in result.lower()
    assert sandboxed_files.saved == [] and sandboxed_files.runs == []


@pytest.mark.parametrize("action", ["write", "build"])
def test_failed_save_is_not_reported_as_success(monkeypatch, sandboxed_files, action):
    monkeypatch.setattr(helper, "_get_gemini", lambda: ScriptedGemini(CODE))
    monkeypatch.setattr(helper, "_save_file", lambda *_: "Could not save: permission denied")
    monkeypatch.setattr(helper, "_run_in_sandbox", lambda *_: pytest.fail("save failed"))

    result = helper.code_helper({"action": action, "description": "test"})

    assert "could not" in result.lower() and "permission denied" in result
    assert "saved to:" not in result.lower()


def test_failed_save_of_fix_stops_before_another_execution(monkeypatch, sandboxed_files):
    gemini = ScriptedGemini(CODE, "print('fixed')")
    monkeypatch.setattr(helper, "_get_gemini", lambda: gemini)
    calls = []
    monkeypatch.setattr(
        helper, "_run_in_sandbox",
        lambda *_: calls.append("run") or ExecutionResult(1, "", "oops"),
    )
    saves = []

    def save(_path, content):
        saves.append(content)
        return "saved" if len(saves) == 1 else "Could not save: permission denied"

    monkeypatch.setattr(helper, "_save_file", save)

    result = helper.code_helper({"action": "build", "description": "test"})

    assert "could not fix" in result.lower() and "permission denied" in result
    assert len(saves) == 2 and calls == ["run"]


@pytest.mark.parametrize(
    ("stdout", "stderr"),
    [("", ""), ("partial output", ""), ("", "operation refused")],
)
def test_run_reports_nonzero_exit_without_real_host_execution(monkeypatch, tmp_path, stdout, stderr):
    script = tmp_path / "example.py"
    script.write_text("pass", encoding="utf-8")
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 7, stdout, stderr)

    monkeypatch.setattr(helper.subprocess, "run", run)

    result = helper.code_helper({"action": "run", "file_path": str(script)})

    assert "exit code 7" in result
    assert stdout in result and stderr in result
    assert len(calls) == 1
