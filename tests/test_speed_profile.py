"""Granular speed profile: TurnProfile maths (always) and per-derivative gates (live data)."""

from __future__ import annotations

import json
import types

import pytest
from latency_data import FIRST_SOUND_MAX, PLAYBACK_MAX, PREFILL_MAX, load_turns

from runtime.latency_profile import TurnProfile


def test_turn_profile_derivatives():
    p = TurnProfile()
    p.start(100.0)
    p.mark("t_server_ack", 100.1)
    p.mark("t_first_token", 100.5)
    p.mark("t_first_sound", 100.9)
    p.mark("t_first_play", 101.0)
    p.mark("t_first_tool_call", 101.4)
    p.mark("t_turn_end", 103.0)
    d = p.derived()
    assert d["network_s"] == 0.1
    assert d["prefill_s"] == 0.5
    assert d["model_s"] == 0.4
    assert d["first_sound_s"] == 0.9
    assert d["playback_s"] == 0.1
    assert d["tool_s"] == 0.5
    assert d["total_s"] == 3.0


def test_turn_profile_ignores_marks_after_end_and_first_wins():
    p = TurnProfile()
    p.start(0.0)
    p.mark("t_first_sound", 1.0)
    p.mark("t_first_sound", 2.0)
    p.mark("t_turn_end", 3.0)
    p.mark("t_first_play", 4.0)
    p.note_usage(types.SimpleNamespace(total_token_count=9, prompt_token_count=8, cached_content_token_count=None))
    assert p.derived()["first_sound_s"] == 1.0
    assert p.derived()["playback_s"] is None
    assert p.usage == {}


def test_turn_profile_flush_and_line(tmp_path, monkeypatch):
    out = tmp_path / "p.jsonl"
    monkeypatch.setenv("JARVIS_SPEED_PROFILE", str(out))
    p = TurnProfile()
    p.start(0.0)
    p.mark("t_first_sound", 1.0)
    p.note_usage(types.SimpleNamespace(total_token_count=10, prompt_token_count=9, cached_content_token_count=4))
    p.mark("t_turn_end", 2.0)
    p.flush()
    row = json.loads(out.read_text(encoding="utf-8"))
    assert row["first_sound_s"] == 1.0 and row["cached_n"] == 4
    assert "first_sound_s=1.00s" in p.format_line()


@pytest.mark.parametrize("category", ["short", "medium", "long"])
def test_derivatives_within_thresholds(category):
    turns = [t for t in load_turns() if t["category"] == category]
    bad = []
    for t in turns:
        if t.get("prefill_s") is None or t["prefill_s"] > PREFILL_MAX[category]:
            bad.append((t["query"], "prefill_s", t.get("prefill_s")))
        if t.get("model_s") is not None and t["model_s"] > FIRST_SOUND_MAX[category]:
            bad.append((t["query"], "model_s", t["model_s"]))
        if t.get("playback_s") is None or t["playback_s"] > PLAYBACK_MAX:
            bad.append((t["query"], "playback_s", t.get("playback_s")))
    assert not bad, bad
