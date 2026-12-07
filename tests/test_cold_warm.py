"""Cold vs warm: the warm turns must be at least 40% faster than the cold first turn."""

from __future__ import annotations

from statistics import median

from latency_data import WARM_GAIN_MIN, load_setup, load_turns


def test_warm_faster_than_cold():
    turns = [t for t in load_turns() if t["category"] == "short" and t["first_sound_s"] is not None]
    assert len(turns) >= 2, "need a cold and at least one warm short turn"
    cold = (load_setup().get("t_setup_s") or 0) + turns[0]["first_sound_s"]
    warm = median(t["first_sound_s"] for t in turns[1:])
    assert warm <= cold * (1 - WARM_GAIN_MIN), {"cold_s": round(cold, 2), "warm_s": round(warm, 2)}
