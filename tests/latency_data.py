"""Loaders and thresholds shared by the latency acceptance tests."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from latency_queries import QUERIES

ROOT = Path(__file__).resolve().parents[1]
LATENCY_DIR = ROOT / "logs" / "latency"

FIRST_SOUND_MAX = {"short": 1.0, "medium": 1.5, "long": 2.0}
PREFILL_MAX = {"short": 0.8, "medium": 1.2, "long": 1.6}
PLAYBACK_MAX = 0.3
TURN_END_SHORT_MAX = 3.0
PROMPT_MAX = 8000
SETUP_MAX = 3.0
CACHE_RATIO_MIN = 0.5
WARM_GAIN_MIN = 0.4


def result_tag() -> str | None:
    return os.environ.get("JARVIS_LATENCY_TAG")


def load_turns(tag: str | None = None) -> list[dict]:
    """Profile rows joined with their query metadata; skips the test when no run is selected."""
    tag = tag or result_tag()
    if not tag:
        pytest.skip("JARVIS_LATENCY_TAG not set: live acceptance gate not evaluated")
    profile = LATENCY_DIR / f"{tag}_profile.jsonl"
    if not profile.exists():
        pytest.skip(f"no live run data for tag {tag!r}")
    rows = [json.loads(line) for line in profile.read_text(encoding="utf-8").splitlines() if line.strip()]
    meta = {q[0]: q for q in QUERIES}
    turns, seen = [], set()
    for row in rows:
        text = row.get("query")
        if text not in meta or text in seen:
            continue  # later rows of a query are tool follow-up turns
        seen.add(text)
        _, category, tool_regex, kw_regex = meta[text]
        turns.append({**row, "query": text, "category": category, "tool_regex": tool_regex, "kw_regex": kw_regex})
    return turns


def load_setup(tag: str | None = None) -> dict:
    tag = tag or result_tag()
    path = LATENCY_DIR / f"{tag}_setup.json" if tag else None
    if path is None or not path.exists():
        pytest.skip("no setup measurement")
    return json.loads(path.read_text(encoding="utf-8"))
