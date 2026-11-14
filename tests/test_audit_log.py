from __future__ import annotations

import threading

import pytest

from core import confirm
from core.action_loader import ActionRecord, ActionRegistry
from core.audit_log import AuditLog
from core.task_runner import TaskRunner


@pytest.fixture
def approval_fixture(monkeypatch, tmp_path):
    shown, effects = [], []
    done = threading.Event()
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)

    def handler(parameters):
        effects.append(parameters)
        done.set()
        return "done"

    record = ActionRecord(
        name="test_write", handler=handler, valid=True, risk_class="write",
    )
    registry = ActionRegistry({"test_write": record}, lambda _message: None)
    audit = AuditLog(tmp_path / "audit.jsonl")
    runner = TaskRunner(
        registry, run_async=False, require_hud_approval=True, audit_log=audit,
        context_provider=lambda: "test-active-window",
    )
    runner.start("private objective", [{
        "tool": "test_write", "args": {"value": "private value"},
    }])
    assert "[CONFIRMATION_PENDING]" in runner.confirm()
    yield runner, audit, shown, effects, done
    with confirm._lock:
        pending = confirm._pending
        confirm._pending = None
        if pending and pending.timer:
            pending.timer.cancel()


@pytest.mark.parametrize("decision", ["approved", "denied", "expired"])
def test_task_confirmation_decisions_are_audited_without_arguments(approval_fixture, decision):
    runner, audit, shown, effects, done = approval_fixture
    if decision == "expired":
        pending = confirm._pending
        pending.timer.cancel()
        confirm._expire_pending(pending)
        confirm.resolve(True, key=shown[-1][0])
    else:
        confirm.resolve(decision == "approved", key=shown[-1][0])
    if decision == "approved":
        assert done.wait(2)
        assert effects == [{"value": "private value"}]
    else:
        assert runner.status == "cancelled"
        assert effects == []
    entries = audit.entries()
    expected_decisions = (
        ["request", "approved", "execution_started", "executed"]
        if decision == "approved"
        else ["request", decision]
    )
    assert [entry["decision"] for entry in entries] == expected_decisions
    for entry in entries:
        assert entry["action"] == "test_write"
        assert entry["task_id"] and entry["step_id"] == "0"
        assert entry["timestamp"] and len(entry["context_hash"]) == 64
        assert "private" not in str(entry)


def test_audit_failure_cancels_the_approved_action(approval_fixture, monkeypatch, caplog):
    runner, audit, shown, effects, _done = approval_fixture

    def fail(**_kwargs):
        raise PermissionError("synthetic audit failure")

    monkeypatch.setattr(audit, "record_confirmation", fail)
    confirm.resolve(True, key=shown[-1][0])
    assert runner.status == "cancelled"
    assert effects == []
    assert "[F1] Confirmation audit failed" in caplog.text
