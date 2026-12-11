from __future__ import annotations

import gc
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

# Select Qt's headless backend before test modules import any Qt bindings.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --log-level=3")

import tempfile  # noqa: E402

# Existing gate tests exercise the manual HUD flow; auto-approval has its own test.
os.environ["JARVIS_AUTO_APPROVE"] = "0"
os.environ["JARVIS_OPEN_CONSOLE"] = "0"

os.environ.setdefault(
    "JARVIS_AGENT_OS_DB", str(Path(tempfile.mkdtemp(prefix="jv_agentos_")) / "agent_os.db"),
)


@pytest.fixture(scope="module", autouse=True)
def flush_qt_gc_on_main_thread():
    yield
    qt_widgets = sys.modules.get("PyQt6.QtWidgets")
    if qt_widgets is not None:
        app = qt_widgets.QApplication.instance()
        if app is not None:
            app.processEvents()
            gc.collect()


@pytest.fixture(autouse=True)
def fresh_job_manager():
    """Every test gets its own background queue: a job left blocked by one test must not starve the next."""
    from core import task_queue

    task_queue.reset_manager()
    yield
    task_queue.reset_manager()


@pytest.fixture(autouse=True)
def reset_sounddevice_defaults():
    def reset():
        sounddevice = sys.modules.get("sounddevice")
        if sounddevice is not None:
            sounddevice.default.reset()

    reset()
    yield
    reset()


@pytest.fixture(autouse=True)
def restore_subprocess_guards():
    orig_run = getattr(subprocess, "_original_run", subprocess.run)
    orig_popen = getattr(subprocess, "_original_popen", subprocess.Popen)
    yield
    subprocess.run = orig_run
    subprocess.Popen = orig_popen


@dataclass
class FakeClock:
    value: float = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("A monotonic clock cannot move backwards.")
        self.value += seconds


class FakeStreamingProvider:
    """Deterministic async LLM stream; tests release the tail explicitly."""

    caps = {"tools": False}

    def __init__(self, clock: FakeClock):
        import asyncio

        self.clock = clock
        self.started = asyncio.Event()
        self.release_tail = asyncio.Event()
        self.completed = asyncio.Event()
        self.calls = 0
        self.active_calls = 0
        self.max_active_calls = 0
        self.messages: list[list[dict]] = []

    async def chat(self, messages, tools=None, *, stream=True):
        self.calls += 1
        self.active_calls += 1
        self.max_active_calls = max(self.max_active_calls, self.active_calls)
        self.messages.append(list(messages))
        self.started.set()
        try:
            self.clock.advance(0.125)
            yield {"text": "Prima frase. "}
            self.clock.advance(0.125)
            yield {"text": "Seconda frase. "}
            await self.release_tail.wait()
            self.clock.advance(5.0)
            yield {"text": " Fine."}
            self.completed.set()
        finally:
            self.active_calls -= 1


@pytest.fixture(autouse=True)
def isolate_ui_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep every test, including subprocess helpers, away from the user's layout.
    monkeypatch.setenv("JARVIS_UI_LAYOUT", str(tmp_path / "profile" / "ui_layout.json"))


@pytest.fixture(autouse=True)
def reset_ui_theme_palette():
    def _reset() -> None:
        theme_mod = sys.modules.get("ui_components.theme")
        if theme_mod is not None and hasattr(theme_mod, "reset_ui_accent"):
            theme_mod.reset_ui_accent()

    _reset()
    yield
    _reset()


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def fake_streaming_provider(fake_clock: FakeClock) -> FakeStreamingProvider:
    return FakeStreamingProvider(fake_clock)


@pytest.fixture
def temp_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    profile = tmp_path / "jarvis-profile"
    profile.mkdir()
    monkeypatch.setenv("JARVIS_UI_LAYOUT", str(profile / "ui_layout.json"))
    return profile
