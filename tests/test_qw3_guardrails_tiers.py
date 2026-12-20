"""Test stubs for QW-3 (T0–T3 risk classification and symbolic allowlists).

status: unverified (not yet executed via pytest in local .venv).
"""
from __future__ import annotations

import pytest

from core.guardrails import (
    DEFAULT_UNCERTAIN_TIER,
    FLAG_VERIFY_V1_ENV,
    RiskTier,
    SessionApprovalTracker,
    classify_action_risk,
    is_allowed_domain,
    is_allowed_recipient,
    is_risk_policy_enabled,
)


def test_risk_policy_flag_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FLAG_VERIFY_V1_ENV, raising=False)
    assert is_risk_policy_enabled() is False


def test_classify_action_risk_defaults_t2() -> None:
    assert classify_action_risk("get_system_status") is RiskTier.T0
    assert classify_action_risk("save_memory") is RiskTier.T1
    assert classify_action_risk("delete_file") is RiskTier.T3
    assert classify_action_risk("unknown_future_action") is DEFAULT_UNCERTAIN_TIER
    assert DEFAULT_UNCERTAIN_TIER is RiskTier.T2


def test_session_approval_tracker_only_t1_repeated_ok() -> None:
    tracker = SessionApprovalTracker()
    assert tracker.can_auto_approve("get_system_status", "cpu") is True
    assert tracker.can_auto_approve("save_memory", "note_a") is False
    tracker.record_outcome("save_memory", "note_a", "ok")
    assert tracker.can_auto_approve("save_memory", "note_a") is True
    assert tracker.can_auto_approve("save_memory", "note_b") is False
    tracker.record_outcome("delete_file", "tmp.txt", "ok")
    assert tracker.can_auto_approve("delete_file", "tmp.txt") is False


def test_symbolic_allowlists_deny_by_default() -> None:
    assert is_allowed_domain("https://example.com/a", None) is False
    assert is_allowed_domain("https://sub.example.com/a", {"example.com"}) is True
    assert is_allowed_domain("https://evil-example.com", {"example.com"}) is False
    assert is_allowed_recipient("alice@example.com", None) is False
    assert is_allowed_recipient("alice@example.com", {"alice@example.com"}) is True
    assert is_allowed_recipient("bob@example.com", {"@example.com"}) is True
    assert is_allowed_recipient("eve@other.org", {"@example.com"}) is False


@pytest.mark.skip(reason="unverified: richiede test integrati HITL sincrono in ambiente desktop")
def test_hitl_synchronous_gate_integration() -> None:
    pass
