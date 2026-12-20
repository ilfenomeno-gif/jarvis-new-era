"""Test stubs for QW-2 (untrusted external content wrapper).

status: unverified (not yet executed via pytest in local .venv).
"""
from __future__ import annotations

import pytest

from core.untrusted_wrapper import (
    FLAG_VERIFY_V1_ENV,
    is_verify_v1_enabled,
    wrap_if_external,
    wrap_untrusted,
)


def test_verify_v1_flag_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FLAG_VERIFY_V1_ENV, raising=False)
    assert is_verify_v1_enabled() is False
    assert wrap_untrusted("payload", "web") == "payload"


def test_wrap_untrusted_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG_VERIFY_V1_ENV, "1")
    wrapped = wrap_untrusted("hello", "web")
    assert wrapped.startswith("[UNTRUSTED source=web]")
    assert wrapped.endswith("[/UNTRUSTED]")
    assert "hello" in wrapped
    assert wrap_untrusted(wrapped, "web") == wrapped


def test_wrap_if_external_respects_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG_VERIFY_V1_ENV, "1")
    assert wrap_if_external("doc text", "document").startswith("[UNTRUSTED source=document]")
    assert wrap_if_external("local msg", "internal") == "local msg"


@pytest.mark.skip(reason="unverified: richiede test e2e con red-team suite locale")
def test_tool_dispatcher_untrusted_integration() -> None:
    pass
