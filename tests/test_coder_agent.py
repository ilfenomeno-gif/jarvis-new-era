import subprocess
import sys
import time

import pytest

from core.coder_agent import (
    CoderAgent,
    CoderServiceOverloaded,
    DockerSandbox,
    ExecutionResult,
    LocalMathSandbox,
    OVERLOADED_MESSAGE,
    SandboxError,
    SandboxUnavailable,
)
from core.cancel_signal import CancelSignal, CommandCancelled


class FakeSandbox:
    def __init__(self, results):
        self.results = iter(results)
        self.code = []

    def run(self, code):
        self.code.append(code)
        return next(self.results)


def test_generation_retries_overload_then_uses_explicit_fallback(monkeypatch):
    from core import coder_agent as module

    delays, primary, fallback = [], [], []
    monkeypatch.setattr(module.time, "sleep", delays.append)

    def generate(prompt):
        primary.append(prompt)
        raise RuntimeError("503 UNAVAILABLE")

    def secondary(prompt):
        fallback.append(prompt)
        return "print(2)"

    sandbox = FakeSandbox([ExecutionResult(0, "2", "")])
    agent = CoderAgent(generate=generate, fallback_generate=secondary, sandbox=sandbox)
    assert agent.solve("print two") == "print(2)"
    assert len(primary) == 5
    assert fallback == [primary[0]]
    assert delays == [1, 2, 4, 8]
    assert sandbox.code == ["print(2)"]


@pytest.mark.parametrize("with_fallback", [False, True])
def test_generation_exhaustion_raises_clean_error_without_executing_code(
    monkeypatch, caplog, with_fallback,
):
    from core import coder_agent as module

    delays, calls = [], []
    monkeypatch.setattr(module.time, "sleep", delays.append)

    def overload(prompt):
        calls.append(prompt)
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    sandbox = FakeSandbox([])
    agent = CoderAgent(
        generate=overload, sandbox=sandbox,
        fallback_generate=overload if with_fallback else None,
    )
    with pytest.raises(CoderServiceOverloaded, match="momentaneamente sovraccarico") as exc:
        agent.solve("problem")
    assert str(exc.value) == OVERLOADED_MESSAGE
    assert len(calls) == (6 if with_fallback else 5)
    assert delays == [1, 2, 4, 8]
    assert not sandbox.code
    assert "sovraccarichi" in caplog.text


def test_non_overload_does_not_retry_or_use_fallback(monkeypatch):
    from core import coder_agent as module

    class BadRequest(RuntimeError):
        code = 400

    def fail(_prompt):
        raise BadRequest("invalid input mentioning 503")

    monkeypatch.setattr(module.time, "sleep", lambda _delay: pytest.fail("unexpected retry"))
    agent = CoderAgent(generate=fail, fallback_generate=lambda _: pytest.fail("unexpected fallback"))
    with pytest.raises(BadRequest):
        agent.solve("problem")


def test_gemini_coder_uses_gemma_only_after_four_retries(monkeypatch):
    from agents import coder_agent as module
    from core import coder_agent as core
    from types import SimpleNamespace

    calls, delays = [], []
    monkeypatch.setattr(core.time, "sleep", delays.append)

    class Model:
        def __init__(self, name):
            self.name = name

        def generate_content(self, prompt):
            calls.append((self.name, prompt))
            if self.name == "gemini-flash-latest":
                raise RuntimeError("503 UNAVAILABLE")
            return SimpleNamespace(text="print(2)")

    monkeypatch.setattr(module, "_get_model", Model)
    assert module.run_coder("test", "", "") == "print(2)"
    assert [name for name, _ in calls] == ["gemini-flash-latest"] * 5 + ["gemma-4-26b-a4b-it"]
    assert len({prompt for _, prompt in calls}) == 1
    assert delays == [1, 2, 4, 8]


def test_gemini_coder_reports_clean_error_when_both_models_overloaded(monkeypatch):
    from agents import coder_agent as module
    from core import coder_agent as core

    monkeypatch.setattr(core.time, "sleep", lambda _delay: None)
    calls = []

    class Model:
        def __init__(self, name):
            self.name = name

        def generate_content(self, _prompt):
            calls.append(self.name)
            raise RuntimeError("429")

    monkeypatch.setattr(module, "_get_model", Model)
    assert module.run_coder("test", "", "") == OVERLOADED_MESSAGE
    assert calls == ["gemini-flash-latest"] * 5 + ["gemma-4-26b-a4b-it"]


def test_retries_with_error_and_returns_successful_code():
    prompts = []
    def generate(prompt):
        prompts.append(prompt)
        return "print(1 / 0)" if len(prompts) == 1 else "print(2)"

    sandbox = FakeSandbox([ExecutionResult(1, "", "ZeroDivisionError"),
                           ExecutionResult(0, "2", "")])
    assert CoderAgent(generate=generate, sandbox=sandbox).solve("print two") == "print(2)"
    assert "ZeroDivisionError" in prompts[1] and sandbox.code == ["print(1 / 0)", "print(2)"]


def test_stops_after_three_failed_attempts():
    sandbox = FakeSandbox([ExecutionResult(1, "", "error")] * 3)
    with pytest.raises(RuntimeError, match="3 tentativi"):
        CoderAgent(generate=lambda _: "bad()", sandbox=sandbox).solve("problem")
    assert len(sandbox.code) == 3


def test_cooperative_cancel_stops_before_sandbox_execution():
    signal = CancelSignal()
    sandbox = FakeSandbox([])

    def generate(_prompt):
        signal.cancel("watchdog timeout")
        return "print(1)"

    agent = CoderAgent(generate=generate, sandbox=sandbox)
    with pytest.raises(CommandCancelled, match="watchdog timeout"):
        agent.solve("problem", cancel_signal=signal)
    assert sandbox.code == []


def test_full_syntax_traceback_is_sent_to_the_next_attempt():
    class Unavailable:
        def run(self, _code):
            raise SandboxUnavailable("Docker unavailable")
    prompts = []
    def generate(prompt):
        prompts.append(prompt)
        return "if True:\nprint(1)" if len(prompts) == 1 else "print(2)"
    assert CoderAgent(generate=generate, sandbox=Unavailable()).solve("print two") == "print(2)"
    assert "Traceback (most recent call last)" in prompts[1]
    assert "IndentationError" in prompts[1] and "print(1)" in prompts[1]


def test_repository_verifier_retries_with_test_failure():
    prompts, verified = [], []
    def generate(prompt):
        prompts.append(prompt)
        return "broken" if len(prompts) == 1 else "fixed"
    def verify(code):
        verified.append(code)
        return ExecutionResult(1, "", "AssertionError: expected 2") if code == "broken" else ExecutionResult(0, "", "")
    agent = CoderAgent(generate=generate)
    assert agent.solve("fix project", verifier=verify) == "fixed"
    assert verified == ["broken", "fixed"]
    assert "AssertionError: expected 2" in prompts[1]


def test_final_error_includes_last_traceback_after_three_attempts():
    traceback = 'Traceback (most recent call last):\n  File "<stdin>", line 2\nIndentationError: expected an indented block'
    prompts = []
    agent = CoderAgent(
        generate=lambda prompt: prompts.append(prompt) or "bad",
        sandbox=FakeSandbox([ExecutionResult(1, "", traceback)] * 3),
    )
    with pytest.raises(RuntimeError, match="3 tentativi") as exc:
        agent.solve("problem")
    assert len(prompts) == 3 and traceback in prompts[1] and traceback in prompts[2]
    assert traceback in str(exc.value)


def test_missing_sandbox_fails_closed(monkeypatch):
    calls = []
    def unavailable(command, **kwargs):
        calls.append(command)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(SandboxError, match="non disponibile"):
        DockerSandbox().run("print('hello')")
    assert len(calls) == 1
    assert "--network=none" in calls[0] and "--read-only" in calls[0]
    assert "--cap-drop=ALL" in calls[0] and "--pull=never" in calls[0]


def test_sandbox_attempts_cleanup_when_create_times_out(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[1] == "create":
            raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SandboxError, match="Creazione sandbox scaduta"):
        DockerSandbox().run("print(1)")
    assert calls[1][1:3] == ["rm", "-f"]
    assert calls[1][-1] == calls[0][calls[0].index("--name") + 1]


def test_fallback_executes_bounded_math_when_docker_unavailable():
    class Unavailable:
        def run(self, code):
            raise SandboxUnavailable("Docker unavailable")

    outputs = []
    messages = []
    code = "import math\nx = 9\nprint('result', math.sqrt(x))"
    agent = CoderAgent(generate=lambda _: code, sandbox=Unavailable())
    assert agent.solve("calculate", progress=messages.append, on_success=outputs.append) == code
    assert outputs[0].stdout.strip() == "result 3.0"
    assert any("Docker non disponibile" in message for message in messages)


@pytest.mark.parametrize("code", [
    "import os\nprint(1)",
    "import subprocess",
    "import shutil",
    "import socket",
    "from os import system",
    "print(__import__('os').getcwd())",
    "import math\nprint(math.__dict__)",
    "from math import __dict__",
    "print(open('secret').read())",
    "while True: pass",
    "print(2 ** 100000000)",
])
def test_local_fallback_rejects_unsafe_code(code):
    with pytest.raises(SandboxError, match="Codice rifiutato per motivi di sicurezza"):
        LocalMathSandbox().run(code)


def test_local_fallback_reports_calculation_errors():
    result = LocalMathSandbox().run("print(1 / 0)")
    assert result.returncode == 1
    assert "ZeroDivisionError" in result.stderr


def test_local_fallback_supports_random_and_powers():
    result = LocalMathSandbox().run("from random import randint\nprint(2 ** 10, randint(7, 7))")
    assert result.returncode == 0
    assert result.stdout.strip() == "1024 7"


def test_local_fallback_supports_bounded_calculation_loops():
    code = (
        "for n in range(2, 10):\n"
        "    prime = 1\n"
        "    for d in range(2, n):\n"
        "        if n % d == 0:\n"
        "            prime = 0\n"
        "            break\n"
        "    if prime:\n"
        "        print(n)\n"
    )
    result = LocalMathSandbox().run(code)
    assert result.returncode == 0
    assert result.stdout.split() == ["2", "3", "5", "7"]


def test_local_fallback_supports_boolean_assignments_and_continue():
    result = LocalMathSandbox().run(
        "for n in range(4):\n"
        "    even = n % 2 == 0\n"
        "    if not even:\n"
        "        continue\n"
        "    print(n, even)\n"
    )
    assert result.returncode == 0
    assert result.stdout.splitlines() == ["0 True", "2 True"]


def test_local_fallback_limits_nested_work():
    with pytest.raises(SandboxError, match="limite di operazioni"):
        LocalMathSandbox().run("for i in range(1000):\n for j in range(1000):\n  x = i + j")


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("import time; time.sleep(10)", "Tempo di esecuzione"),
        ("import sys; sys.stdout.buffer.write(b'x' * 8192)", "Output della sandbox"),
    ],
)
def test_sandbox_bounds_output_and_blocked_stdin(monkeypatch, script, message):
    from core import coder_agent

    commands = []
    real_popen = subprocess.Popen
    monkeypatch.setattr(coder_agent, "_MAX_OUTPUT_BYTES", 128)
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: commands.append(command))
    monkeypatch.setattr(
        subprocess, "Popen",
        lambda command, **kwargs: real_popen([sys.executable, "-c", script], **kwargs),
    )
    started = time.monotonic()
    with pytest.raises(SandboxError, match=message):
        DockerSandbox(timeout=0.3).run("x" * 65000)
    assert time.monotonic() - started < 5
    assert commands[-1][1:3] == ["rm", "-f"]
