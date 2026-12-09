"""screen_control: mocked capture/input and the human-in-the-loop gate."""
from __future__ import annotations

import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

from core import agent_os, confirm, tool_slim
from plugins import screen_control


class FakePyAutoGui(ModuleType):
    FAILSAFE = False

    def __init__(self):
        super().__init__("pyautogui")
        self.calls = []

    def size(self):
        return (1920, 1080)

    def click(self, x, y, button="left"):
        self.calls.append(("click", x, y, button))

    def write(self, text, interval=0):
        self.calls.append(("write", text))

    def press(self, key):
        self.calls.append(("press", key))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def scroll(self, amount):
        self.calls.append(("scroll", amount))


class FakeMss(ModuleType):
    def __init__(self):
        super().__init__("mss")
        self.grabbed = []

    def mss(self):
        outer = self

        class Session:
            monitors = [{"left": 0, "top": 0, "width": 4, "height": 2}]

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def grab(self, monitor):
                outer.grabbed.append(monitor)
                size = (monitor["width"], monitor["height"])
                return SimpleNamespace(size=size, rgb=bytes(size[0] * size[1] * 3))

        return Session()


@pytest.fixture
def env(tmp_path, monkeypatch):
    gui, fake_mss = FakePyAutoGui(), FakeMss()
    monkeypatch.setitem(sys.modules, "pyautogui", gui)
    monkeypatch.setitem(sys.modules, "mss", fake_mss)
    monkeypatch.setattr(screen_control, "screen_dir", lambda: tmp_path / ".screen")
    kernel = agent_os.AgentOS(tmp_path / "os.db")
    monkeypatch.setattr(agent_os, "_kernel", kernel)
    monkeypatch.setattr("core.unrestricted_mode.is_unrestricted_active", lambda: False)
    requests = []

    def fake_request(key, title, detail, run, **kwargs):
        requests.append({"key": key, "title": title, "run": run, **kwargs})
        return "[CONFIRMATION_PENDING] on screen"

    monkeypatch.setattr(confirm, "request", fake_request)
    return SimpleNamespace(gui=gui, mss=fake_mss, kernel=kernel, requests=requests, tmp=tmp_path)


def call(**params):
    return json.loads(screen_control.run(params))


def test_capture_saves_latest_png_and_honours_region(env):
    out = call(action="capture", region=[10, 20, 4, 2])
    assert out["ok"] and out["width"] == 4 and out["height"] == 2
    assert (env.tmp / ".screen" / "latest.png").read_bytes().startswith(b"\x89PNG")
    assert env.mss.grabbed[-1] == {"left": 10, "top": 20, "width": 4, "height": 2}
    assert not env.requests  # capture never asks for confirmation


def test_capture_rejects_bad_region(env):
    assert not call(action="capture", region=[0, 0, 0, 5])["ok"]


@pytest.mark.parametrize("params", [
    {"action": "click", "x": 5, "y": 6},
    {"action": "type", "text": "hello"},
    {"action": "press", "key": "ctrl+l"},
    {"action": "scroll", "amount": -3},
])
def test_input_requires_keyed_confirmation_and_does_nothing_until_approved(env, params):
    out = call(**params)
    assert out["pending_confirmation"] and not env.gui.calls
    request = env.requests[-1]
    assert request["require_keyed"] is True and request["key"] == "screen_control_input"
    request["run"]()  # the user approves on the HUD
    assert env.gui.calls


def test_input_runs_without_prompt_inside_approved_task(env):
    env.kernel.grant("screen_control", "task", ttl=60)
    assert call(action="click", x=5, y=6, button="right")["approved_by"] == "task"
    assert call(action="press", key="enter")["ok"]
    assert call(action="scroll", amount=2)["ok"]
    assert env.gui.calls == [("click", 5, 6, "right"), ("press", "enter"), ("scroll", 200)]
    assert not env.requests


def test_approve_task_goes_through_hud_and_model_cannot_self_approve(env):
    assert call(action="approve_task", goal="fill the form", minutes=5, confirmed=True)["pending_confirmation"]
    assert not screen_control.task_approved()
    request = env.requests[-1]
    assert request["key"] == "screen_control_task" and request["require_keyed"] is True
    request["run"]()
    assert screen_control.task_approved()
    call(action="revoke_task")
    assert not screen_control.task_approved()


def test_input_validation_blocks_unsafe_values(env):
    env.kernel.grant("screen_control", "task", ttl=60)
    assert not call(action="type", text="x" * 1001)["ok"]
    assert not call(action="click", x="1", y=2)["ok"]
    assert not call(action="press", key="f13")["ok"]
    assert not call(action="scroll", amount=99)["ok"]
    assert call(action="click", x=5000, y=5)["ok"] is False  # outside the screen
    assert not env.gui.calls


def test_emergency_stop_blocks_input(env, monkeypatch):
    env.kernel.grant("screen_control", "task", ttl=60)
    monkeypatch.setattr("core.computer_use.emergency_stop_triggered", lambda: True)
    out = call(action="click", x=1, y=1)
    assert not out["ok"] and not env.gui.calls


def test_unknown_action_and_tool_exposure():
    assert not call(action="format_disk")["ok"]
    assert "screen_control" in tool_slim.KEEP_TOOLS
    assert screen_control.PLUGIN["name"] == "screen_control"


def test_capture_is_shared_with_gemini_live(env):
    from runtime.tool_dispatcher import _share_screen_capture
    import main

    result = screen_control.run({"action": "capture"})
    live = SimpleNamespace(_pending_vision=None)
    live.share_screen_capture = lambda path: main.JarvisLive.share_screen_capture(live, path)
    shared = json.loads(_share_screen_capture(live, {"action": "capture"}, result))
    image, mime, _question, angle = live._pending_vision
    assert mime == "image/jpeg" and image[:2] == b"\xff\xd8" and angle == "screen"
    assert "VISION_ACTIVE" in shared["vision"]
    # failed captures and input actions are never forwarded
    live._pending_vision = None
    assert _share_screen_capture(live, {"action": "capture"}, json.dumps({"ok": False})) == json.dumps({"ok": False})
    _share_screen_capture(live, {"action": "click"}, result)
    assert live._pending_vision is None


def test_screen_policy_is_wired_into_the_prompt():
    import main

    assert "screen_control" in main.SCREEN_POLICY and "guarda lo schermo" in main.SCREEN_POLICY
    assert "SCREEN_POLICY" in open(main.__file__, encoding="utf-8").read().split("class JarvisLive", 1)[1]


def test_chrome_devtools_attaches_to_existing_chrome():
    from pathlib import Path

    cfg = json.loads((Path(__file__).resolve().parents[1] / "config" / "mcp_servers.example.json").read_text(encoding="utf-8"))
    server = cfg["servers"]["chrome-devtools"]
    assert server["enabled"] is True and "--browser-url=http://127.0.0.1:9222" in server["command"]
    assert {"click", "fill", "navigate_page"} <= set(server["confirm_tools"])
    assert set(server["confirm_tools"]) <= set(server["allowed_tools"])
