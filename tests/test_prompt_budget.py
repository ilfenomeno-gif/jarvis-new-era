"""Prompt budget: every measured turn must stay at or below 8,000 prompt tokens."""

from __future__ import annotations

from latency_data import PROMPT_MAX, load_turns


def test_prompt_tokens_within_budget():
    turns = load_turns()
    missing = [t["query"] for t in turns if t.get("prompt_n") is None]
    assert not missing, f"prompt_n not reported for {missing}"
    bad = [(t["query"], t["prompt_n"]) for t in turns if t["prompt_n"] > PROMPT_MAX]
    assert not bad, bad
