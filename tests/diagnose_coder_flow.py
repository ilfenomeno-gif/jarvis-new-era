"""Isolated, mocked coder-flow diagnosis; does not launch Jarvis or use a real model.

Scenarios A/A1 were first recorded against the pre-fix code_helper (one classification call,
no retry); the assertions now describe the bounded-retry behavior.
"""
from __future__ import annotations

import faulthandler
import logging
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
START = time.perf_counter()
OUT = sys.stdout


def trace(message: str) -> None:
    OUT.write(f"[T+{time.perf_counter() - START:0.3f}s] {message}\n")
    OUT.flush()


class TimedOutput:
    def __init__(self) -> None:
        self.pending = ""

    def write(self, text: str) -> int:
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            if line:
                trace(line)
        return len(text)

    def flush(self) -> None:
        if self.pending:
            trace(self.pending)
            self.pending = ""


def main_diagnosis() -> None:
    from contextlib import redirect_stdout

    trace("IMPORT: begin")
    import actions.code_helper as helper
    import actions.coder_agent as action
    import core.action_loader as loader
    import core.coder_agent as coder
    import core.confirm as confirm
    import main
    from core.tool_router import ToolRouter

    class TraceHandler(logging.Handler):
        def emit(self, record):
            for line in record.getMessage().splitlines():
                trace("LOG: " + line)

    handler = TraceHandler()
    for logger_name in ("main", "core.coder_agent"):
        logger = logging.getLogger(logger_name)
        logger.handlers = [handler]
        logger.propagate = False

    trace("IMPORT: actions.coder_agent, core.coder_agent, core.action_loader, main: done")
    phrase = "scrivi ed esegui uno script Python che calcola i numeri primi fino a 100"
    code = (
        "for n in range(2, 101):\n"
        "    prime = True\n"
        "    for d in range(2, n):\n"
        "        if n % d == 0:\n"
        "            prime = False\n"
        "            break\n"
        "    if prime:\n"
        "        print(n)\n"
    )
    trace("ROUTER: compare feature-flag states for the same phrase")
    declarations = [{"name": "multi_agent_coder"}, {"name": "code_helper"}]
    with patch.dict(os.environ, {"JARVIS_MULTI_AGENT": "0"}):
        names = [entry["name"] for entry in ToolRouter().select_for_request(phrase, declarations)]
        trace(f"ROUTER: JARVIS_MULTI_AGENT=0 -> {names}")
    with patch.dict(os.environ, {"JARVIS_MULTI_AGENT": "1"}):
        names = [entry["name"] for entry in ToolRouter().select_for_request(phrase, declarations)]
        trace(f"ROUTER: JARVIS_MULTI_AGENT=1 -> {names}")

    trace("SCENARIO A0: actual logged call action=run with inline code and no file path")
    result = helper.code_helper({"action": "run", "code": code, "language": "python"})
    trace(f"OUTPUT inline run: {result}")
    assert result.startswith("Inline code cannot be run directly")

    trace("SCENARIO A: auto build; fake Gemini, fake file save, sandbox only")
    calls = []
    runs = []
    sandbox_runs = []
    original_detect = helper._detect_intent
    original_write = helper._write

    class FakeGemini:
        def generate_content(self, _prompt):
            calls.append(1)
            trace(f"Gemini mock call {len(calls)}")
            if len(calls) == 1:
                trace("Gemini mock: 503 UNAVAILABLE")
                raise RuntimeError("503 UNAVAILABLE")
            trace("Gemini mock: valid Python source")
            return SimpleNamespace(text=code)

    def detect(*args):
        trace("INTENT: begin")
        result = original_detect(*args)
        trace(f"INTENT: end -> {result}")
        return result

    def write(*args):
        trace("GENERATION/write: begin")
        result = original_write(*args)
        trace("GENERATION/write: end")
        return result

    def save(_path, _content):
        trace("SAVE: mocked in memory; no file written")
        return "mock save"

    def run(*_args):
        runs.append(True)
        trace("EXECUTION: unexpected host invocation")
        return "host execution"

    def sandbox(code_text, timeout):
        sandbox_runs.append((code_text, timeout))
        trace("SANDBOX: mocked isolated execution")
        return coder.ExecutionResult(0, "2 3 5", "")

    player = SimpleNamespace(write_log=lambda message: trace(f"UI mock: {message.replace(chr(10), ' | ')}"))
    with (
        patch.object(helper, "_get_gemini", return_value=FakeGemini()),
        patch.object(helper, "_detect_intent", side_effect=detect),
        patch.object(helper, "_write", side_effect=write),
        patch.object(helper, "_save_file", side_effect=save),
        patch.object(helper, "_resolve_save_path", return_value=Path("diagnostic-memory.py")),
        patch.object(helper, "_run_file", side_effect=run),
        patch.object(helper, "_run_in_sandbox", side_effect=sandbox),
        redirect_stdout(TimedOutput()),
    ):
        result = helper.code_helper({"action": "auto", "description": phrase}, player=player)
    trace(f"OUTPUT code_helper: {result.splitlines()[0]}")
    trace(f"EXECUTION code_helper: host={len(runs)}; sandbox={len(sandbox_runs)}")
    assert len(calls) == 2 and not runs and len(sandbox_runs) == 1
    assert result.startswith("Build complete")

    trace("SCENARIO A1: code generation returns mock 503 after bounded retries")
    persistent_calls = []

    class UnavailableGemini:
        def generate_content(self, _prompt):
            persistent_calls.append(1)
            trace(f"Gemini mock call {len(persistent_calls)}: 503 UNAVAILABLE")
            raise RuntimeError("503 UNAVAILABLE")

    with patch.object(helper, "_get_gemini", return_value=UnavailableGemini()), redirect_stdout(TimedOutput()):
        result = helper.code_helper({"action": "auto", "description": phrase})
    trace(f"OUTPUT persistent 503: {result}; total calls={len(persistent_calls)}")
    assert len(persistent_calls) == helper.TRANSIENT_RETRIES + 1 and result == coder.OVERLOADED_MESSAGE

    trace("SCENARIO B: multi_agent_coder; injected mock generator and real restricted local sandbox")
    attempts = []
    real_agent = coder.CoderAgent

    def generate(_prompt):
        attempts.append(1)
        trace(f"GENERATION mock call {len(attempts)}")
        if len(attempts) == 1:
            trace("GENERATION mock: 503 UNAVAILABLE; backoff is real")
            raise RuntimeError("503 UNAVAILABLE")
        trace("GENERATION mock: valid Python source")
        return code

    class TracedSandbox:
        def run(self, source):
            trace("SANDBOX: restricted local interpreter begin; no Docker container")
            result = coder.LocalMathSandbox().run(source)
            trace(f"SANDBOX/EXECUTION: end, returncode={result.returncode}")
            return result

    record = loader._validate(action, "coder_agent.py")
    registry = loader.ActionRegistry({record.name: record}, trace)
    live = object.__new__(main.JarvisLive)
    live._action_registry = registry
    with patch.dict(os.environ, {"JARVIS_MULTI_AGENT": "1", "JARVIS_HARNESS": "0"}):
        trace(f"CONFIRM: risk={registry.risk_class(record.name)}, "
              f"requires_confirmation={live._action_requires_confirmation(record.name, {'problem': phrase})}")
        trace(f"CONFIRM: pending_title={confirm.pending_title()!r} (isolated process only)")
        with patch.object(coder, "CoderAgent", side_effect=lambda: real_agent(
            generate=generate, sandbox=TracedSandbox()
        )):
            result = registry.run(record.name, {"problem": phrase}, ctx={"player": player})
    trace(f"OUTPUT multi_agent_coder: {result}")
    assert len(attempts) == 2 and result.startswith("Script verificato")

    trace("SCENARIO C: FIFO worker with a simulated completed handler and missing idle signal")
    old_timeout, old_watchdog = main._COMMAND_IDLE_TIMEOUT_SECONDS, main._QUEUE_WATCHDOG_SECONDS
    main._COMMAND_IDLE_TIMEOUT_SECONDS, main._QUEUE_WATCHDOG_SECONDS = 0.3, 1.0
    simulated = object.__new__(main.JarvisLive)
    simulated._command_fifo = queue.Queue()
    simulated._command_idle_event = threading.Event()
    simulated._command_idle_event.set()
    simulated._is_processing = False
    simulated.ui = SimpleNamespace(write_log=lambda message: trace(f"FIFO UI: {message}"))
    simulated._hud = SimpleNamespace(push_chat=lambda _role, message: trace(f"FIFO HUD: {message}"))
    simulated._queue_log = lambda phase, detail="": trace(f"DIAG-FIFO: {phase} {detail}")
    handled = threading.Event()

    def idle(value):
        trace(f"DIAG-FIFO: _set_task_idle({value})")
        if value:
            simulated._command_idle_event.set()
        else:
            simulated._command_idle_event.clear()

    def process(text, *, from_hud):
        trace(f"DIAG-FIFO: execute begin (mock handler; from_hud={from_hud})")
        idle(False)
        trace("DIAG-FIFO: execute end; idle intentionally remains false")
        handled.set()

    simulated._set_task_idle = idle
    simulated._process_text_command = process
    worker = threading.Thread(target=simulated._run_command_queue, name="jarvis-command-fifo", daemon=True)
    worker.start()
    simulated._command_fifo.put((phrase, True))
    try:
        if not handled.wait(2):
            raise RuntimeError("FIFO mock handler did not start")
        time.sleep(0.05)
        trace(f"FIFO: _is_processing={simulated._is_processing}; idle={simulated._command_idle_event.is_set()}")
        frame = sys._current_frames().get(worker.ident)
        if frame is None:
            raise RuntimeError("FIFO worker frame unavailable")
        for line in traceback.format_stack(frame):
            for part in line.rstrip().splitlines():
                trace("FIFO STACK: " + part.strip())
        simulated._command_fifo.join()
        trace(f"FIFO: after timeout idle={simulated._command_idle_event.is_set()}")
        assert simulated._command_idle_event.is_set()
    finally:
        simulated._command_fifo.put(None)
        worker.join(timeout=3)
        main._COMMAND_IDLE_TIMEOUT_SECONDS, main._QUEUE_WATCHDOG_SECONDS = old_timeout, old_watchdog
        if worker.is_alive():
            raise RuntimeError("FIFO diagnostic worker did not stop")
    trace("SCENARIO D: watchdog with a deliberately blocked mock handler; timeout accelerated")
    main._COMMAND_IDLE_TIMEOUT_SECONDS, main._QUEUE_WATCHDOG_SECONDS = 1.0, 0.3
    gate = threading.Event()
    watchdog_fired = threading.Event()
    entered = threading.Event()
    simulated._command_fifo = queue.Queue()
    simulated._command_idle_event.set()
    simulated.ui = SimpleNamespace(write_log=lambda message: (
        trace(f"FIFO UI: {message}"), watchdog_fired.set()
    ))

    def blocked(text, *, from_hud):
        trace("DIAG-FIFO: mock execute blocks on a controlled threading.Event")
        idle(False)
        entered.set()
        gate.wait(2)
        trace("DIAG-FIFO: mock execute released")

    simulated._process_text_command = blocked
    worker = threading.Thread(target=simulated._run_command_queue, name="jarvis-command-fifo", daemon=True)
    worker.start()
    try:
        time.sleep(0.35)
        trace(f"FIFO idle before command: _is_processing={simulated._is_processing}; watchdog not started")
        simulated._command_fifo.put((phrase, True))
        if not entered.wait(2) or not watchdog_fired.wait(2):
            raise RuntimeError("FIFO watchdog did not fire in the controlled scenario")
        gate.set()
        simulated._command_fifo.join()
        trace("FIFO: watchdog fired and queue released in simulation")
    finally:
        gate.set()
        simulated._command_fifo.put(None)
        worker.join(timeout=3)
        main._COMMAND_IDLE_TIMEOUT_SECONDS, main._QUEUE_WATCHDOG_SECONDS = old_timeout, old_watchdog
        if worker.is_alive():
            raise RuntimeError("FIFO watchdog diagnostic worker did not stop")
    trace("DONE")


if __name__ == "__main__":
    faulthandler.dump_traceback_later(30, file=sys.stderr)
    try:
        main_diagnosis()
    finally:
        faulthandler.cancel_dump_traceback_later()
