from __future__ import annotations

import json

from actions import cua_driver as cua
from core.agent_os import AgentOS


def _kernel(tmp_path, policy=None):
    pol = tmp_path / "policy.json"
    if policy is not None:
        pol.write_text(json.dumps(policy), encoding="utf-8")
    return AgentOS(tmp_path / "os.db", pol)


def test_policy_denies_dangerous_actions_and_protected_paths(tmp_path):
    k = _kernel(tmp_path)
    assert not k.mediate("cua_driver", {"action": "KILL_APP"}).allowed
    assert not k.mediate("cua_driver", {"action": "call", "tool": "kill_app"}).allowed
    assert not k.mediate("terminal_assistant", {"command": r"type C:\Users\x\.ssh\id_rsa"}).allowed
    assert k.mediate("terminal_assistant", {"action": "system_info"}).allowed


def test_policy_file_extends_builtin_and_rate_limit(tmp_path):
    k = _kernel(tmp_path, {"deny_tools": ["evil"], "rate_limit_per_minute": {"ping": 2}})
    assert not k.mediate("evil", {}).allowed
    assert k.mediate("ping", {}).allowed and k.mediate("ping", {}).allowed
    assert "Rate limit" in k.mediate("ping", {}).reason
    assert not k.mediate("cua_driver", {"action": "install_extension"}).allowed


def test_task_memory_persists_and_resumes(tmp_path):
    k = _kernel(tmp_path)
    task = k.begin_task("organizza file")
    k.record_step("terminal_assistant", {"action": "find_files"}, "ok")
    k.finish_task(task["id"], "paused", "stop")
    reopened = _kernel(tmp_path)
    assert reopened.active_task is None
    resumed = reopened.resume_task(task["id"])
    assert resumed["status"] == "active" and resumed["steps"][0]["tool"] == "terminal_assistant"
    assert reopened.list_tasks()[0]["goal"] == "organizza file"


def test_registry_blocks_denied_call_and_logs_step(tmp_path, monkeypatch):
    from core import agent_os as mod
    from core.action_loader import ActionRecord, ActionRegistry
    from core.audit_log import AuditLog

    kernel = _kernel(tmp_path)
    monkeypatch.setattr(mod, "_kernel", kernel)
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    kernel.begin_task("t")
    calls = []
    registry = ActionRegistry(
        {"cua_driver": ActionRecord(name="cua_driver", handler=lambda parameters=None, **_: calls.append(parameters) or "ran",
                                    valid=True, risk_class="write")},
        lambda _m: None, audit_log=AuditLog(tmp_path / "a.jsonl"), context_provider=lambda: "w",
    )
    assert registry.run("cua_driver", {"action": "kill_app"}).startswith("[AGENT_OS_DENIED]")
    assert calls == []
    assert registry.run("cua_driver", {"action": "status"}) == "ran"
    steps = kernel.get_task(kernel.active_task)["steps"]
    assert steps[0]["outcome"].startswith("DENIED") and steps[1]["outcome"] == "ran"


def test_cua_driver_slims_state_and_builds_token(monkeypatch):
    monkeypatch.setattr(cua, "find_driver", lambda: "cua.exe")
    state = {"snapshot_id": "s1", "pid": 7, "window_id": 9, "window_title": "t",
             "tree_markdown": "- [0] Document", "screenshot_png_b64": "AAAA" * 100}
    seen = []

    def fake_run(exe, args, stdin=None):
        tool, payload = args[1], json.loads(args[2])
        seen.append((tool, payload))
        if tool == "list_windows":
            return 0, json.dumps({"windows": [{"window_id": 9, "is_on_screen": True, "z_index": 1}]})
        return 0, json.dumps(state) if tool == "get_window_state" else "{}"

    monkeypatch.setattr(cua, "_run", fake_run)
    out = json.loads(json.loads(cua.cua_driver({"action": "get_window_state", "pid": 7}))["output"])
    assert out["snapshot_id"] == "s1" and "screenshot_png_b64" not in out
    cua.cua_driver({"action": "type_text", "pid": 7, "element_index": 0, "text": "hi"})
    tool, payload = seen[-1]
    assert tool == "type_text" and payload["element_token"] == "s1:0" and payload["session"] == "jarvis"
    assert json.loads(cua.cua_driver({"action": "call", "tool": "kill_app"}))["ok"] is False


def test_cua_driver_read_actions_skip_hud_approval():
    from core.action_loader import _is_read_only_action_call as ro

    assert ro("cua_driver", {"action": "get_window_state"}) and ro("agent_os", {"action": "task_begin"})
    assert not ro("cua_driver", {"action": "type_text"}) and not ro("cua_driver", {"action": "click"})


def test_launched_app_pid_grant_skips_approval_only_for_that_pid(tmp_path):
    from core.action_loader import _has_app_grant

    k = _kernel(tmp_path)
    k.grant("cua_pid", 42)
    assert _has_app_grant(k, "cua_driver", {"action": "type_text", "pid": 42})
    assert not _has_app_grant(k, "cua_driver", {"action": "type_text", "pid": 43})
    assert not _has_app_grant(k, "cua_driver", {"action": "launch_app", "pid": 42})
    k.grant("cua_pid", 7, ttl=-1)
    assert not k.granted("cua_pid", 7)


def test_auto_approve_runs_without_hud_except_power_actions(monkeypatch):
    from core import confirm

    monkeypatch.setenv("JARVIS_AUTO_APPROVE", "1")
    decisions = []
    out = confirm.request("x", "Approve action: demo", "d", lambda: "ran", on_decision=decisions.append)
    assert out == "ran" and decisions == ["approved"]
    # Power actions still go through the on-screen gate (no UI bound -> refused, not run).
    assert "not available" in confirm.request("shutdown", "Shut down", "d", lambda: "ran")
    monkeypatch.setenv("JARVIS_AUTO_APPROVE", "0")
    assert "not available" in confirm.request("x", "t", "d", lambda: "ran")


def test_cua_grant_never_uses_wildcard_pid_zero(tmp_path, monkeypatch):
    from core import agent_os as mod
    from core.action_loader import _has_app_grant

    k = _kernel(tmp_path)
    monkeypatch.setattr(mod, "_kernel", k)
    with cua._STATE_LOCK:
        cua._ACTIVE.clear()

    cua._grant_launched({"new_windows": [{"pid": 555, "app_name": "notepad.exe"}], "pid": 556})
    assert k.granted("cua_pid", 555)
    assert k.granted("cua_pid", 556)
    assert not k.granted("cua_pid", 0)

    k.grant("cua_pid", 0)
    assert not _has_app_grant(k, "cua_driver", {"action": "click", "pid": 0})
    assert _has_app_grant(k, "cua_driver", {"action": "click"})

    with cua._STATE_LOCK:
        cua._ACTIVE["pid"] = 999
    assert not _has_app_grant(k, "cua_driver", {"action": "click"})

