"""Implicit cache efficiency: cached_n / prompt_n >= 0.5 from the third turn on."""

from __future__ import annotations

import pytest
from latency_data import CACHE_RATIO_MIN, load_turns


def test_cache_hit_ratio_from_turn_three():
    turns = load_turns()
    if not any(t.get("cached_n") is not None for t in turns):
        pytest.skip("caching: non misurabile (server does not expose cached_n)")
    low = [
        (i, t["query"], t["cached_n"], t["prompt_n"])
        for i, t in enumerate(turns, 1)
        if i >= 3 and (t.get("cached_n") or 0) / t["prompt_n"] < CACHE_RATIO_MIN
    ]
    assert not low, low
