import pytest

from core.action_loader import ActionRegistry
from core.task_runner import TaskRunner, plan_for


@pytest.fixture(autouse=True)
def isolate_confirmation_audit(monkeypatch, tmp_path):
    from core import task_runner

    monkeypatch.setattr(task_runner, "_AUDIT_PATH", tmp_path / "audit.jsonl")


def make_registry(log, fail=()):
    from core.action_loader import ActionRecord

    def rec(name, risk):
        def handler(parameters, **_):
            log.append((name, dict(parameters)))
            return "No ready-made model" if name in fail else f"{name} ok"
        return ActionRecord(name=name, description="d", parameters={"type": "OBJECT"}, handler=handler,
                            file=name + ".py", valid=True, risk_class=risk)

    return ActionRegistry({n: rec(n, r) for n, r in (
        ("viewer_3d", "read"), ("search_3d_model", "write"), ("generate_3d_model", "write"),
        ("task_runner_start", "read"))}, lambda m: None)


def runner(log, **kw):
    return TaskRunner(make_registry(log, **kw), run_async=False)


def test_pc_explanation_runs_all_read_steps_without_pausing():
    log = []
    r = runner(log)
    out = r.start("Smonta il PC e spiegami la CPU evidenziandola")
    assert r.status == "done"
    assert [c[1]["mode"] for c in log] == ["load_model", "explode_model", "highlight_part"]
    assert log[0][1]["model"] == "cad/pc.glb" and log[2][1]["part"] == "cpu"
    assert "done" in out


def test_ferrari_task_pauses_on_write_then_continues_after_confirm(monkeypatch):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    log = []
    r = runner(log)
    r.start("Cerca una Ferrari, creala in 3D e passala in realistic")
    assert r.status == "awaiting_confirmation" and log == []
    assert "task_runner_confirm" in r.status_text()
    r.confirm()
    assert r.status == "done"
    assert [c[0] for c in log] == ["search_3d_model", "viewer_3d"]
    assert log[0][1]["query"] == "ferrari"
    assert log[1][1] == {"mode": "set_material_style", "style": "realistic"}


def test_failed_search_uses_the_generation_fallback(monkeypatch):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    log = []
    r = runner(log, fail=("search_3d_model",))
    r.start("Cerca una Ferrari, creala in 3D e passala in realistic")
    r.confirm()
    assert [c[0] for c in log] == ["search_3d_model", "generate_3d_model", "viewer_3d"]
    assert r.status == "done"


def test_cancel_stops_before_running_write_steps():
    log = []
    r = runner(log)
    r.start("Cerca una Ferrari, creala in 3D e passala in realistic")
    assert r.cancel() == "Task cancelled."
    assert r.status == "cancelled" and log == []
    assert r.confirm() == "No step is waiting for confirmation."


def test_custom_steps_validation_and_single_task():
    log = []
    r = runner(log)
    assert "Invalid plan" in r.start("x", [{"tool": "nope"}])
    assert "Invalid plan" in r.start("x", [{"tool": "task_runner_start"}])
    assert "could not plan" in r.start("racconta una barzelletta")
    r.start("x", [{"tool": "viewer_3d", "args": {"mode": "clear_model"}},
                  {"tool": "generate_3d_model", "args": {"prompt": "a"}}])
    assert r.status == "awaiting_confirmation"
    assert "already active" in r.start("y", [{"tool": "viewer_3d"}])


def test_async_run_completes_in_background():
    log = []
    r = TaskRunner(make_registry(log))
    r.start("Smonta il PC e spiegami la RAM")
    r.wait(5)
    assert r.status == "done" and log[-1][1]["part"] == "ram"


def test_plan_for_unknown_objective_is_empty():
    assert plan_for("che ore sono") == []


def test_snapshot_reports_real_progress_for_idle_waiting_and_done_tasks():
    r = runner([])
    assert r.snapshot() == {
        "status": "idle", "completed": 0, "total": 0, "progress": 0,
    }
    r.start("x", [{"tool": "search_3d_model", "args": {"query": "q"}}])
    assert r.snapshot() == {
        "status": "awaiting_confirmation", "completed": 0, "total": 1, "progress": 0,
    }
    r.confirm()
    assert r.snapshot() == {
        "status": "done", "completed": 1, "total": 1, "progress": 100,
    }


def test_direct_write_action_is_tracked_and_completes_without_confirmation(monkeypatch):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    log = []
    r = runner(log)

    result = r.run_direct("generate_3d_model", {"prompt": "a shiny red apple"})

    assert result == "generate_3d_model ok"
    assert log == [("generate_3d_model", {"prompt": "a shiny red apple"})]
    assert r.snapshot() == {
        "status": "done", "completed": 1, "total": 1, "progress": 100,
    }


def test_direct_write_action_does_not_replace_an_active_plan():
    log = []
    r = runner(log)
    r.start("x", [{"tool": "search_3d_model", "args": {"query": "q"}}])

    assert r.run_direct("generate_3d_model", {"prompt": "apple"}) is None
    assert r.status == "awaiting_confirmation" and log == []


def test_live_tool_dispatch_tracks_single_generation_without_confirmation(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    import asyncio
    from types import SimpleNamespace

    import main
    from core import task_runner as task_runner_module
    from core.action_loader import ActionRecord

    calls = []

    def generate(parameters, player=None):
        calls.append((parameters, player))
        return "Model generated and shown."

    registry = ActionRegistry(
        {
            "generate_3d_model": ActionRecord(
                name="generate_3d_model",
                description="Generate a model",
                parameters={"type": "OBJECT"},
                handler=generate,
                valid=True,
                risk_class="write",
            )
        },
        lambda _message: None,
    )

    class Ui:
        muted = False

        def set_state(self, _state):
            pass

    ui = Ui()
    r = TaskRunner(
        registry,
        lambda: {"player": ui},
        run_async=False,
        checkpoint_path=tmp_path / "task.json",
    )
    monkeypatch.setattr(task_runner_module, "get_runner", lambda: r)
    monkeypatch.setattr(main, "require_policy_file", lambda: None)
    monkeypatch.setattr(main, "route_tool", lambda *_args: None)
    jarvis = object.__new__(main.JarvisLive)
    jarvis.ui = ui
    jarvis._last_user_text = "crea una mela"
    jarvis.speak = lambda _text: None
    jarvis._action_registry = registry
    call = SimpleNamespace(
        id="generation-test",
        name="generate_3d_model",
        args={"prompt": "a shiny red apple"},
    )

    response = asyncio.run(jarvis._execute_tool(call))

    assert response.response["result"] == "Model generated and shown."
    assert calls == [({"prompt": "a shiny red apple"}, ui)]
    assert r.snapshot() == {
        "status": "done", "completed": 1, "total": 1, "progress": 100,
    }


def test_action_files_expose_the_four_tools():
    from pathlib import Path

    from core.action_loader import discover_actions
    names = discover_actions(Path(__file__).resolve().parent.parent / "actions", logger=lambda m: None).names()
    assert {"search_3d_model", "task_runner_start", "task_runner_status",
            "task_runner_cancel", "task_runner_confirm"} <= names


def test_read_step_with_write_fallback_requires_confirmation(monkeypatch):
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "0")
    log = []
    r = runner(log, fail=("viewer_3d",))
    r.start("x", [{"tool": "viewer_3d", "args": {"mode": "load_model"},
                   "fallback": {"tool": "generate_3d_model", "args": {"prompt": "a"}}}])
    assert r.status == "awaiting_confirmation" and log == []
    r.confirm()
    assert [c[0] for c in log] == ["viewer_3d", "generate_3d_model"]


def test_cancelled_thread_cannot_touch_new_run():
    import threading
    log, gate = [], threading.Event()
    reg = make_registry(log)
    slow = reg._actions["viewer_3d"].handler

    def blocking(parameters, **kw):
        gate.wait(5)
        return slow(parameters, **kw)

    reg._actions["viewer_3d"].handler = blocking
    r = TaskRunner(reg)
    r.start("a", [{"tool": "viewer_3d", "args": {"mode": "one"}}, {"tool": "viewer_3d", "args": {"mode": "two"}}])
    old = r._thread
    r.cancel()
    r.start("b", [{"tool": "search_3d_model", "args": {"query": "q"}}])
    gate.set()
    old.join(5)
    assert r.objective == "b" and r.status == "awaiting_confirmation" and r.index == 0
    assert [c[1].get("mode") for c in log] == ["one"]


def test_checkpoint_is_written(tmp_path):
    import json
    path = tmp_path / "cp.json"
    r = TaskRunner(make_registry([]), run_async=False, checkpoint_path=path)
    r.start("Smonta il PC e spiegami la RAM")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["status"] == "done" and len(data["steps"]) == 3 and data["run_id"]


def _strict_runner(log, checkpoint_path=None):
    return TaskRunner(
        make_registry(log), run_async=False, checkpoint_path=checkpoint_path,
        require_hud_approval=True,
        context_provider=lambda: "test-active-window",
    )


def test_strict_runner_fails_closed_without_keyed_hud(monkeypatch):
    from core import confirm

    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    log = []
    r = _strict_runner(log)
    r.start("test", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])

    assert "not available" in r.confirm().lower()
    assert r.status == "awaiting_confirmation" and log == []


def test_strict_runner_rejects_unkeyed_confirmation_interface(monkeypatch):
    from core import confirm

    shown, log = [], []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(lambda *args: shown.append(args), lambda: None)
    r = _strict_runner(log)
    r.start("test", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])

    assert "not available" in r.confirm().lower()
    confirm.resolve(True)
    assert shown == [] and log == [] and r.status == "awaiting_confirmation"


def test_keyed_confirmation_cannot_auto_approve_without_hud(monkeypatch):
    from core import confirm

    monkeypatch.setenv("JARVIS_AUTO_APPROVE", "1")
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    log = []
    runner = _strict_runner(log)
    runner.start("test", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    assert "not available" in runner.confirm().lower()
    assert runner.status == "awaiting_confirmation" and log == []


def test_strict_runner_only_executes_after_keyed_hud_approval(monkeypatch):
    import threading

    from core import confirm

    shown, done, log = [], threading.Event(), []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)
    r = _strict_runner(log)
    original = r._registry._actions["generate_3d_model"].handler

    def handler(parameters, **kwargs):
        result = original(parameters, **kwargs)
        done.set()
        return result

    r._registry._actions["generate_3d_model"].handler = handler
    r.start("test", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    assert "[CONFIRMATION_PENDING]" in r.confirm()
    assert log == [] and "apple" in shown[0][2]
    confirm.resolve(True, key="wrong")
    assert log == []
    confirm.resolve(True, key=shown[0][0])
    assert done.wait(2)
    assert log == [("generate_3d_model", {"prompt": "apple"})]


def _window_batch_runner(log, context_provider=lambda: "test-active-window"):
    from core.action_loader import ActionRecord

    def record(name, risk):
        def handler(parameters, **_kwargs):
            log.append((name, dict(parameters)))
            return "Done"
        return ActionRecord(name=name, handler=handler, valid=True, risk_class=risk)

    registry = ActionRegistry({
        name: record(name, risk)
        for name, risk in (
            ("arrange_windows", "write"),
            ("move_window_to_monitor", "write"),
            ("terminal_run", "destructive"),
        )
    }, lambda _message: None)
    return TaskRunner(
        registry, run_async=False, require_hud_approval=True,
        context_provider=context_provider,
    )


def _bind_batch_hud(monkeypatch):
    import threading

    from core import confirm

    shown, finished = [], threading.Event()
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(
        lambda *args: shown.append(args), lambda *_: None,
        lambda _message: finished.set(), keyed=True,
    )
    return shown, finished


def _window_batch_plan():
    return [
        {"tool": "arrange_windows", "args": {"layout": "grid"}},
        {"tool": "move_window_to_monitor", "args": {"window_title": "Editor", "monitor_index": 1}},
    ]


def test_window_batch_runs_only_after_one_keyed_hud_approval(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    monkeypatch.setenv("JARVIS_AUTO_APPROVE", "1")
    log = []
    runner = _window_batch_runner(log)
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    assert "[CONFIRMATION_PENDING]" in runner.confirm()
    assert log == []
    assert "arrange_windows" in shown[0][2] and "move_window_to_monitor" in shown[0][2]
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "done"
    assert [name for name, _ in log] == ["arrange_windows", "move_window_to_monitor"]
    assert len(shown) == 1


def test_window_batch_is_available_through_start_tool(monkeypatch):
    from actions.task_runner_start import task_runner_start
    from core import confirm, task_runner

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    monkeypatch.setattr(task_runner, "_RUNNER", runner)
    result = task_runner_start({
        "objective": "Organizza finestre",
        "steps": _window_batch_plan(),
        "batch_confirmation": True,
    })
    assert "task_runner_confirm" in result
    assert "[CONFIRMATION_PENDING]" in runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "done" and len(log) == 2


def test_window_batch_executes_real_window_action_handlers(monkeypatch):
    from actions import arrange_windows, move_window_to_monitor, task_runner_start
    from core import confirm, task_runner
    from core.action_loader import ActionRecord

    shown, finished = _bind_batch_hud(monkeypatch)
    operations = []

    def fake_monitor(_operation, **kwargs):
        operations.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(arrange_windows, "call_monitor", fake_monitor)
    monkeypatch.setattr(move_window_to_monitor, "call_monitor", fake_monitor)
    registry = ActionRegistry({
        module.TOOL["name"]: ActionRecord(
            name=module.TOOL["name"], handler=module.run,
            valid=True, risk_class=module.TOOL["risk_class"],
        )
        for module in (arrange_windows, move_window_to_monitor)
    }, lambda _message: None)
    runner = TaskRunner(
        registry, run_async=False, require_hud_approval=True,
        context_provider=lambda: "test-active-window",
    )
    monkeypatch.setattr(task_runner, "_RUNNER", runner)
    task_runner_start.task_runner_start({
        "objective": "Organizza finestre",
        "steps": _window_batch_plan(),
        "batch_confirmation": True,
    })
    runner.confirm()
    assert operations == []
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "done"
    assert operations == [
        {"layout": "grid", "monitor_index": None},
        {"window_title": "Editor", "monitor_index": 1},
    ]


def test_window_batch_denial_runs_no_actions(monkeypatch):
    from core import confirm

    shown, _finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    confirm.resolve(False, key=shown[0][0])
    assert runner.status == "cancelled" and log == []


def test_window_batch_splits_when_details_would_not_fit_hud(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    plan = _window_batch_plan()
    plan[1]["args"]["window_title"] = "x" * 150
    runner.start("Organizza finestre", plan, batch_confirmation=True)
    runner.confirm()
    assert "move_window_to_monitor" not in shown[0][2]
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "awaiting_confirmation"
    assert [name for name, _ in log] == ["arrange_windows"]


def test_window_batch_rejects_mutated_future_action(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    runner.steps[1]["args"]["monitor_index"] = 2
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert log == [] and runner.status == "awaiting_confirmation"


def test_window_batch_stops_on_context_change(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    context = ["same"]
    runner = _window_batch_runner(log, lambda: context[0])
    original = runner._registry._actions["arrange_windows"].handler

    def change_context(parameters, **kwargs):
        result = original(parameters, **kwargs)
        context[0] = "changed"
        return result

    runner._registry._actions["arrange_windows"].handler = change_context
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "failed"
    assert [name for name, _ in log] == ["arrange_windows"]


def test_window_batch_stops_if_window_action_reports_failure(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    runner._registry._actions["arrange_windows"].handler = (
        lambda parameters, **_kwargs: {"ok": False, "error": "Monitor unavailable"}
    )
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "failed"
    assert "Monitor unavailable" in runner.status_text()
    assert log == []


def test_window_batch_stops_if_execution_audit_fails(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    original = runner._audit.record_confirmation

    def audit(**kwargs):
        if kwargs["decision"] == "execution_started":
            raise OSError("audit unavailable")
        return original(**kwargs)

    monkeypatch.setattr(runner._audit, "record_confirmation", audit)
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "failed"
    assert "check whether the action ran" in runner.status_text()
    assert log == []


def test_window_batch_rechecks_future_step_after_first_action(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    original = runner._registry._actions["arrange_windows"].handler

    def mutate_future_step(parameters, **kwargs):
        result = original(parameters, **kwargs)
        runner.steps[1]["args"]["monitor_index"] = 2
        return result

    runner._registry._actions["arrange_windows"].handler = mutate_future_step
    runner.start("Organizza finestre", _window_batch_plan(), batch_confirmation=True)
    runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "failed"
    assert [name for name, _ in log] == ["arrange_windows"]


def test_window_batch_leaves_destructive_step_for_separate_confirmation(monkeypatch):
    from core import confirm

    shown, finished = _bind_batch_hud(monkeypatch)
    log = []
    runner = _window_batch_runner(log)
    runner.start("Test", _window_batch_plan() + [
        {"tool": "terminal_run", "args": {"command": "status"}},
    ], batch_confirmation=True)
    runner.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[0][0])
    assert finished.wait(2)
    assert runner.status == "awaiting_confirmation"
    assert [name for name, _ in log] == ["arrange_windows", "move_window_to_monitor"]
    assert "terminal_run" not in shown[0][2]


def test_batch_confirmation_refuses_non_keyed_mode():
    r = runner([])
    assert "requires keyed HUD approval" in r.start(
        "Test", [{"tool": "viewer_3d"}], batch_confirmation=True,
    )
    assert r.status == "idle"


def test_strict_runner_denial_or_expiry_has_no_effect(monkeypatch):
    from core import confirm

    shown, log = [], []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)
    r = _strict_runner(log)
    for mode in ("deny", "expire"):
        r.start(mode, [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
        r.confirm()
        pending = confirm._pending
        if mode == "deny":
            confirm.resolve(False, key=shown[-1][0])
        else:
            confirm._expire_pending(pending)
            pending.timer.cancel()
            confirm.resolve(True, key=shown[-1][0])
        assert r.status == "cancelled" and log == []


def test_strict_runner_rejects_mutated_step_and_stale_confirmation(monkeypatch):
    import threading

    from core import confirm

    shown, log, finished = [], [], threading.Event()
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(
        lambda *args: shown.append(args), lambda *_: None,
        lambda _message: finished.set(), keyed=True,
    )
    r = _strict_runner(log)
    r.start("old", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    r.confirm()
    old_key = shown[-1][0]
    r.cancel()
    r.start("new", [{"tool": "generate_3d_model", "args": {"prompt": "pear"}}])
    finished.clear()
    confirm.resolve(True, key=old_key)
    assert finished.wait(2)
    assert r.status == "awaiting_confirmation" and log == []
    r.confirm()
    r.steps[0]["args"]["prompt"] = "changed"
    finished.clear()
    confirm.resolve(True, key=shown[-1][0])
    assert finished.wait(2)
    assert r.status != "done" and log == []


def test_strict_direct_write_and_fallback_cannot_bypass_hud(monkeypatch):
    from core import confirm

    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    log = []
    r = _strict_runner(log)
    result = r.run_direct("generate_3d_model", {"prompt": "apple"})
    assert "awaiting_confirmation" in result and log == []
    assert r.run_direct("generate_3d_model", {"prompt": "pear"}) is not None
    r.cancel()
    result = r.start("fallback", [{
        "tool": "viewer_3d",
        "fallback": {"tool": "generate_3d_model", "args": {"prompt": "apple"}},
    }])
    assert "fallback" in result.lower() and log == []


def test_strict_checkpoint_excludes_task_arguments_and_results(monkeypatch, tmp_path):
    import json
    import threading

    from core import confirm

    shown, finished, log = [], threading.Event(), []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(
        lambda *args: shown.append(args), lambda *_: None,
        lambda _message: finished.set(), keyed=True,
    )
    checkpoint = tmp_path / "checkpoint.json"
    r = _strict_runner(log, checkpoint)
    r.start("private objective", [{"tool": "generate_3d_model", "args": {"prompt": "private argument"}}])
    r.confirm()
    finished.clear()
    confirm.resolve(True, key=shown[-1][0])
    assert finished.wait(2)
    text = checkpoint.read_text(encoding="utf-8")
    data = json.loads(text)
    assert "private objective" not in text and "private argument" not in text
    assert "generate_3d_model ok" not in text
    assert data["details_redacted"] and data["status"] == "done"


def test_strict_runner_rejects_sensitive_arguments_before_checkpoint(tmp_path):
    log = []
    checkpoint = tmp_path / "checkpoint.json"
    r = _strict_runner(log, checkpoint)

    result = r.start("example", [{
        "tool": "generate_3d_model", "args": {"nested": {"password": "synthetic-secret"}},
    }])

    assert "sensitive" in result.lower()
    assert not checkpoint.exists() and log == []


def test_strict_approval_details_fit_the_actual_hud_boundary(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace

    import ui
    from core import confirm

    shown, log = [], []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    signal = SimpleNamespace(emit=lambda *args: shown.append(args))
    fake_ui = SimpleNamespace(_win=SimpleNamespace(_confirm_sig=signal))
    confirm.bind(
        lambda *args: ui.JarvisUI.show_confirm(fake_ui, *args),
        lambda *_: None, keyed=True,
    )
    base = json.dumps(
        {"tool": "generate_3d_model", "risk": "write", "args": {"prompt": ""}},
        ensure_ascii=False, sort_keys=True,
    )
    prompt = "x" * (confirm.HUD_DETAIL_LIMIT - len(base))
    r = _strict_runner(log)
    r.start("test", [{"tool": "generate_3d_model", "args": {"prompt": prompt}}])
    assert "[CONFIRMATION_PENDING]" in r.confirm()
    assert len(shown[0][2]) == confirm.HUD_DETAIL_LIMIT and prompt in shown[0][2]
    confirm.resolve(False, key=shown[0][0])

    checkpoint = tmp_path / "checkpoint.json"
    r = _strict_runner(log, checkpoint)
    result = r.start("test", [{"tool": "generate_3d_model", "args": {"prompt": prompt + "x"}}])
    assert "hud limit" in result.lower()
    assert log == [] and not checkpoint.exists()


def test_strict_checkpoint_write_error_is_logged(monkeypatch, tmp_path, caplog):
    from pathlib import Path

    path = tmp_path / "checkpoint.json"
    original = Path.write_text

    def write_text(self, *args, **kwargs):
        if self == path.with_name(path.name + ".tmp"):
            raise PermissionError("synthetic checkpoint failure")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text)
    r = _strict_runner([], path)
    r.start("example", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    assert "TaskRunner checkpoint write failed (PermissionError)" in caplog.text


def test_strict_runner_rechecks_after_hud_before_execution(monkeypatch):
    import threading

    from core import confirm

    shown, finished, log = [], threading.Event(), []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(
        lambda *args: shown.append(args), lambda *_: None,
        lambda _message: finished.set(), keyed=True,
    )
    r = _strict_runner(log)
    r.start("example", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    r.confirm()
    original_go = r._go

    def mutate_then_go(run_id):
        r.steps[0]["args"]["prompt"] = "changed after approval"
        original_go(run_id)

    monkeypatch.setattr(r, "_go", mutate_then_go)
    finished.clear()
    confirm.resolve(True, key=shown[-1][0])
    assert finished.wait(2)
    assert r.status == "failed" and log == []


def test_feature_flag_gates_the_discoverable_confirmation_action(monkeypatch):
    from actions.task_runner_confirm import task_runner_confirm
    from core import confirm, task_runner

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    monkeypatch.setattr(task_runner.TaskRunner, "_save", lambda _self: None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    monkeypatch.setattr(confirm, "active_context_hash", lambda: "test-active-window")
    monkeypatch.setattr(task_runner, "_RUNNER", None)
    log = []
    r = task_runner.configure(make_registry(log))
    r.start("example", [{"tool": "generate_3d_model", "args": {"prompt": "apple"}}])
    r.wait(2)

    assert "not available" in task_runner_confirm({}).lower()
    assert r.status == "awaiting_confirmation" and log == []
