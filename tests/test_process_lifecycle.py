"""Tests for shared child process lifecycle cleanup and web chatbot bridge closing."""
from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace

import actions.web_chatbot as web_chatbot_action
import core.jarvis_runtime as jarvis_runtime
from core.process_lifecycle import attach_kill_on_close_job


def test_attach_kill_on_close_job_handles_invalid_inputs():
    assert attach_kill_on_close_job(None) is False
    assert attach_kill_on_close_job(SimpleNamespace(_handle=None, pid=None)) is False
    assert attach_kill_on_close_job(SimpleNamespace(_handle=None, pid=0)) is False


def test_attach_kill_on_close_job_real_subprocess():
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(0.1)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        result = attach_kill_on_close_job(proc)
        if os.name == "nt":
            assert isinstance(result, bool)
        else:
            assert result is False
    finally:
        proc.wait(timeout=5)


def test_close_default_bridge_closes_and_resets_singleton(monkeypatch):
    closed = []

    class FakeBridge:
        def close(self):
            closed.append("closed")

    monkeypatch.setattr(web_chatbot_action, "_DEFAULT_BRIDGE", FakeBridge())
    web_chatbot_action.close_default_bridge()

    assert closed == ["closed"]
    assert web_chatbot_action._DEFAULT_BRIDGE is None

    # Idempotent on second call
    web_chatbot_action.close_default_bridge()
    assert closed == ["closed"]


def test_shutdown_runtime_invokes_close_default_bridge(monkeypatch):
    calls = []
    monkeypatch.setattr(web_chatbot_action, "close_default_bridge", lambda: calls.append("bridge"))
    monkeypatch.setattr(jarvis_runtime, "_runtime", None)

    jarvis_runtime.shutdown_runtime()

    assert calls == ["bridge"]
