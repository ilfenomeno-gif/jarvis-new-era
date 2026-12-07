"""Tests for HumanComputerSkills and HumanComputerAgent human-parity desktop operator."""
from __future__ import annotations

import json

import pytest

from core import computer_use
from core.human_computer_agent import HumanComputerAgent, parse_action_plan
from core.human_computer_skills import (
    SkillResult,
    execute_human_action,
    scale_coordinates,
)
from core.unified_computer_loop import UnifiedComputerLoop
from core.unrestricted_mode import (
    reset_unrestricted_controller,
    set_unrestricted,
    trigger_kill_switch,
)


@pytest.fixture(autouse=True)
def _clean_unrestricted():
    reset_unrestricted_controller(load_persisted=False)
    computer_use.reset_emergency_stop()
    yield
    computer_use.reset_emergency_stop()
    reset_unrestricted_controller(load_persisted=False)


def test_scale_coordinates_normalized_and_clamped() -> None:
    assert scale_coordinates(500, 500, 1920, 1080, normalized=True) == (960, 540)
    assert scale_coordinates(0, 0, 1920, 1080, normalized=True) == (0, 0)
    assert scale_coordinates(1500, -20, 1920, 1080, normalized=True) == (1919, 0)
    assert scale_coordinates(2500, 900, 1920, 1080, normalized=False) == (1919, 900)


def test_parse_action_plan_fenced_and_invalid() -> None:
    plan = parse_action_plan(
        'Ecco la mossa:\n```json\n{"thought": "click menu", "action": "Click", "args": {"x": 120, "y": 40}}\n```'
    )
    assert plan["action"] == "click"
    assert plan["args"] == {"x": 120, "y": 40}

    with pytest.raises((ValueError, TypeError, json.JSONDecodeError)):
        parse_action_plan("nessun json valido")


def test_human_skills_safety_url_shell_and_kill_switch() -> None:
    # open_url blocks unsafe schemes
    bad_url = execute_human_action("open_url", {"url": "javascript:alert(1)"})
    assert bad_url.ok is False

    # run_shell blocked when Unrestricted is OFF
    denied_shell = execute_human_action("run_shell", {"command": "Write-Output hi"})
    assert denied_shell.ok is False and "Unrestricted" in denied_shell.error

    # run_shell works when Unrestricted is ON
    set_unrestricted(True, source="cli")
    ok_shell = execute_human_action("run_shell", {"command": "Write-Output 'JARVIS_OK'"})
    assert ok_shell.ok is True and "JARVIS_OK" in ok_shell.output

    # Kill-switch blocks further actions immediately
    trigger_kill_switch("test_kill")
    with pytest.raises(RuntimeError, match="Ctrl\\+Alt\\+Esc"):
        execute_human_action("click", {"x": 100, "y": 100})


def test_human_computer_agent_closed_loop_with_unified_loop(tmp_path) -> None:
    set_unrestricted(True, source="hud")
    obs_counter = {"n": 0}
    actions_executed: list[tuple[str, dict, tuple[int, int] | None, bool]] = []

    def fake_observer(target_app: str = "", include_uia: bool = True) -> dict:
        obs_counter["n"] += 1
        return {
            "screen_width": 1920,
            "screen_height": 1080,
            "state_hash": f"obs-{obs_counter['n']}",
            "foreground_process": "notepad.exe" if obs_counter["n"] >= 2 else "explorer.exe",
            "window_title": "Senza titolo - Blocco note",
            "uia_rich": True,
        }

    steps_plan = [
        {"thought": "apri app", "action": "open_app", "args": {"name": "notepad"}},
        {"thought": "clicca editor", "action": "click", "args": {"x": 500, "y": 500}},
        {"thought": "scrivi ciao", "action": "type_text", "args": {"text": "Ciao èàù", "enter": True}},
        {"thought": "salva con scorciatoia", "action": "hotkey", "args": {"keys": ["ctrl", "s"]}},
        {"thought": "fatto", "action": "done", "args": {}, "done_summary": "Nota creata e salvata"},
    ]

    def fake_planner(goal: str, obs: dict, history: list, stall_hint: str) -> dict:
        idx = len(history)
        return steps_plan[min(idx, len(steps_plan) - 1)]

    def fake_executor(action: str, args: dict, *, screen_size=None, normalized: bool = False) -> SkillResult:
        actions_executed.append((action, dict(args), screen_size, normalized))
        return SkillResult(ok=True, action=action, output=f"ran {action}")

    agent = HumanComputerAgent(planner=fake_planner, observer=fake_observer, executor=fake_executor)
    loop = UnifiedComputerLoop(db_path=tmp_path / "human_runs.db", step_executor=agent)

    res = loop.run("Apri blocco note, scrivi Ciao e salva", target_app="notepad.exe")
    assert res["status"] == "completed"
    assert res["steps_executed"] == 5
    assert [a[0] for a in actions_executed] == ["open_app", "click", "type_text", "hotkey"]
    assert all(a[3] is True for a in actions_executed)
    loop.close()


def test_capture_observation_graceful_when_bitblt_blocked(monkeypatch) -> None:
    from core.human_computer_skills import capture_observation

    monkeypatch.setattr("core.human_computer_skills._safe_grab_screen", lambda: None)
    obs = capture_observation(target_app="notepad.exe", include_uia=False)
    assert obs["image_bytes"] == b""
    assert obs["perceptual_hash"] == "no_screen"
    assert obs["screen_width"] > 0 and obs["screen_height"] > 0


def test_capture_observation_unpacks_computer_use_tuple(monkeypatch) -> None:
    from PIL import Image

    from core.human_computer_skills import capture_observation

    fake_img = Image.new("RGB", (1920, 1080), color=(25, 60, 110))
    monkeypatch.setattr(
        "core.computer_use.capture_screen",
        lambda: (fake_img, {"left": 0, "top": 0, "width": 1920, "height": 1080}),
    )
    obs = capture_observation(target_app="notepad.exe", include_uia=False)
    assert len(obs["image_bytes"]) > 1000
    assert obs["screen_width"] == 1920 and obs["screen_height"] == 1080
    assert obs["perceptual_hash"] != "no_screen"


def test_unified_loop_persists_failed_status_on_executor_crash(tmp_path) -> None:
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom executor failure")

    loop = UnifiedComputerLoop(db_path=tmp_path / "fail_runs.db", step_executor=boom)
    res = loop.run("crash cleanly", target_app="notepad.exe", run_id="run_fail_1")
    assert res["status"] == "failed"
    saved = loop.get_run("run_fail_1")
    assert saved is not None and saved["status"] == "failed"
    assert "boom executor failure" in saved["history"][0]["error"]
    loop.close()
