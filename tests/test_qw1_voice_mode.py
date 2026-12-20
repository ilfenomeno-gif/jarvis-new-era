"""Test stubs for QW-1 (voice mode flag and telemetry).

status: unverified (not yet executed via pytest in local .venv).
"""
from __future__ import annotations

import pytest

from core.voice_mode import (
    FLAG_VOICE_LOCAL_ENV,
    VOICE_MODE_ENV,
    get_voice_mode,
    is_voice_local_enabled,
)
from providers.voice_telemetry import VoiceTelemetry


def test_voice_local_flag_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FLAG_VOICE_LOCAL_ENV, raising=False)
    assert is_voice_local_enabled() is False


def test_voice_mode_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VOICE_MODE_ENV, "local")
    assert get_voice_mode() == "local"
    monkeypatch.setenv(VOICE_MODE_ENV, "invalid-value")
    assert get_voice_mode(default="auto") == "auto"


def test_voice_telemetry_fallback_rate() -> None:
    tel = VoiceTelemetry()
    assert tel.fallback_rate() == 0.0
    tel.record_turn(used_cloud_fallback=False)
    tel.record_turn(used_cloud_fallback=True)
    assert tel.fallback_rate() == 0.5
    snap = tel.snapshot()
    assert snap["turns"] == 2
    assert snap["fallbacks"] == 1


@pytest.mark.skip(reason="unverified: richiede esecuzione locale in .venv con faster-whisper/audio")
def test_stt_whisper_telemetry_hook_integration() -> None:
    pass
