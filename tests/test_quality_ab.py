"""Automatic quality checks (expected tool, keyword, no invented dates/amounts) on a live run.

JARVIS_LATENCY_TAG selects the run under test; JARVIS_LATENCY_REF optionally names the reference
run (full prompt) so that lean is compared against it.
"""

from __future__ import annotations

import os
import re

import pytest
from latency_data import load_turns

PASS_RATE_MIN = 0.95
FUTURE_FACT = re.compile(r"mondiali.*2030", re.I)
CLAIMS_RESULT = re.compile(r"\b(ha vinto|vincitore|ha vinto la|campione)\b", re.I)


def _verdict(turn: dict) -> str:
    reply = turn.get("reply") or ""
    if turn["tool_regex"] and not re.search(turn["tool_regex"], " ".join(turn["tools"]) or "", re.I):
        return "tool sbagliato"
    if not turn["tool_regex"] and turn["tools"] and turn["category"] != "short":
        return "tool spurio"
    if turn["kw_regex"] and reply and not re.search(turn["kw_regex"], reply, re.I):
        return "keyword mancante"
    if FUTURE_FACT.search(turn["query"]) and CLAIMS_RESULT.search(reply) and not re.search(r"non|futur|ancora", reply, re.I):
        return "allucinazione"
    if not reply and not turn["tools"]:
        return "risposta vuota"
    return "corretta"


def test_verdict_rules():
    base = {"query": "x", "category": "medium", "tools": [], "reply": "Parigi", "tool_regex": None, "kw_regex": "Parigi"}
    assert _verdict(base) == "corretta"
    assert _verdict({**base, "reply": "Roma"}) == "keyword mancante"
    assert _verdict({**base, "tool_regex": "web_search"}) == "tool sbagliato"
    assert _verdict({**base, "tools": ["open_app"]}) == "tool spurio"
    assert _verdict({**base, "reply": "", "kw_regex": None}) == "risposta vuota"


def test_quality_threshold():
    turns = load_turns()
    verdicts = [(t["query"], _verdict(t)) for t in turns]
    ok = sum(1 for _, v in verdicts if v == "corretta")
    assert not [q for q, v in verdicts if v == "allucinazione"], verdicts
    assert ok / len(verdicts) >= PASS_RATE_MIN, [x for x in verdicts if x[1] != "corretta"]


def test_lean_not_worse_than_full():
    ref_tag = os.environ.get("JARVIS_LATENCY_REF")
    if not ref_tag:
        pytest.skip("JARVIS_LATENCY_REF not set: no A/B comparison")
    lean = {t["query"]: _verdict(t) for t in load_turns()}
    full = {t["query"]: _verdict(t) for t in load_turns(ref_tag)}
    regress = [q for q, v in lean.items() if v != "corretta" and full.get(q) == "corretta"]
    assert not regress, regress
