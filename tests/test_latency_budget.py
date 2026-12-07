"""Latency budget: query-set shape (always) and per-category first_sound / turn_end gates (live data)."""

from __future__ import annotations

import pytest
from latency_data import FIRST_SOUND_MAX, TURN_END_SHORT_MAX, load_turns
from latency_queries import QUERIES


def test_query_set_shape():
    assert len(QUERIES) == 30
    for category, low, high in (("short", 1, 4), ("medium", 5, 12), ("long", 13, 999)):
        items = [q for q in QUERIES if q[1] == category]
        assert len(items) == 10
        assert all(low <= len(q[0].split()) <= high for q in items), category
        assert any(q[2] for q in items) and any(not q[2] for q in items), category


@pytest.mark.parametrize("category", ["short", "medium", "long"])
def test_first_sound_within_budget(category):
    turns = [t for t in load_turns() if t["category"] == category]
    assert turns, "no measured turns"
    bad = [(t["query"], t["first_sound_s"]) for t in turns if t["first_sound_s"] is None or t["first_sound_s"] > FIRST_SOUND_MAX[category]]
    assert not bad, bad


def test_short_turn_end_within_budget():
    turns = [t for t in load_turns() if t["category"] == "short"]
    bad = [(t["query"], t["turn_end_s"]) for t in turns if t["turn_end_s"] is None or t["turn_end_s"] > TURN_END_SHORT_MAX]
    assert not bad, bad
