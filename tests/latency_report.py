"""Summarise a live run: python tests/latency_report.py <tag> [--baseline]  (writes tests/baseline_*.json)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from latency_data import LATENCY_DIR, load_turns  # noqa: E402

KEYS = ("network_s", "prefill_s", "model_s", "first_sound_s", "playback_s", "tool_s", "turn_end_s")


def summarise(tag: str) -> dict:
    turns = load_turns(tag)
    out: dict = {"tag": tag, "turns": len(turns), "categories": {}}
    for cat in ("short", "medium", "long"):
        rows = [t for t in turns if t["category"] == cat]
        stats = {}
        for key in KEYS + ("prompt_n", "cached_n"):
            vals = [t[key] for t in rows if t.get(key) is not None]
            stats[key] = {"median": round(median(vals), 3), "max": max(vals), "n": len(vals)} if vals else None
        out["categories"][cat] = stats
    setup = LATENCY_DIR / f"{tag}_setup.json"
    out["setup"] = json.loads(setup.read_text()) if setup.exists() else None
    out["per_turn"] = [
        {"query": t["query"], "category": t["category"], **{k: t.get(k) for k in KEYS + ("prompt_n", "cached_n")}, "tools": t["tools"]}
        for t in turns
    ]
    return out


if __name__ == "__main__":
    tag = sys.argv[1]
    data = summarise(tag)
    for cat, stats in data["categories"].items():
        print(cat, {k: (v["median"] if v else None) for k, v in stats.items()})
    print("setup", data["setup"])
    if "--baseline" in sys.argv:
        (ROOT / "tests" / "baseline_latency.json").write_text(
            json.dumps({k: data[k] for k in ("tag", "turns", "categories", "setup")}, indent=1), encoding="utf-8"
        )
        (ROOT / "tests" / "baseline_speed.json").write_text(json.dumps(data["per_turn"], indent=1), encoding="utf-8")
