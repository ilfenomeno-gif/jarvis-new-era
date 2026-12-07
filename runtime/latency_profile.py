"""Per-turn latency profile for the Live receive loop.

Marks are monotonic timestamps; derived values are seconds relative to t_send.
When JARVIS_SPEED_PROFILE names a file, every finished turn is appended to it as JSON.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

MARKS = (
    "t_send", "t_server_ack", "t_first_token", "t_first_sound",
    "t_first_play", "t_first_tool_call", "t_turn_end",
)

# Set by the live harness so every profile row is attributable to the query that caused it.
CURRENT_QUERY: list[str | None] = [None]


class TurnProfile:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.marks: dict[str, float] = {}
        self.usage: dict[str, int | None] = {}
        self.tools: list[str] = []
        self.reply = ""
        self.heard = ""

    @property
    def active(self) -> bool:
        return "t_send" in self.marks

    @property
    def finished(self) -> bool:
        return "t_turn_end" in self.marks

    def start(self, at: float | None = None) -> None:
        self.reset()
        self.marks["t_send"] = time.monotonic() if at is None else at

    def mark(self, name: str, at: float | None = None) -> None:
        if self.active and not self.finished:
            self.marks.setdefault(name, time.monotonic() if at is None else at)

    def note_usage(self, usage) -> None:
        if self.finished or usage is None or not getattr(usage, "total_token_count", None):
            return
        self.usage = {
            "prompt_n": getattr(usage, "prompt_token_count", None),
            "total_n": getattr(usage, "total_token_count", None),
            "cached_n": getattr(usage, "cached_content_token_count", None),
        }

    def derived(self) -> dict[str, float | None]:
        m = self.marks
        base = m.get("t_send")

        def since(name: str) -> float | None:
            return round(m[name] - base, 3) if base is not None and name in m else None

        def gap(later: str, earlier: str) -> float | None:
            if later in m and earlier in m:
                return round(m[later] - m[earlier], 3)
            return None

        return {
            "network_s": since("t_server_ack"),
            "prefill_s": since("t_first_token"),
            "model_s": gap("t_first_sound", "t_first_token"),
            "first_sound_s": since("t_first_sound"),
            "playback_s": gap("t_first_play", "t_first_sound"),
            "first_tool_s": since("t_first_tool_call"),
            "tool_s": gap("t_first_tool_call", "t_first_sound"),
            "turn_end_s": since("t_turn_end"),
            "total_s": since("t_turn_end"),
        }

    def record(self) -> dict:
        return {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "query": CURRENT_QUERY[0],
            **self.derived(),
            **self.usage,
            "tools": list(self.tools),
            "heard": self.heard[:300],
            "reply": self.reply[:1500],
        }

    def format_line(self) -> str:
        d = self.derived()

        def fmt(key: str) -> str:
            return "none" if d[key] is None else f"{d[key]:.2f}s"

        return (
            f"[LAT] last_user_text->first_sound_s={fmt('first_sound_s')}"
            f"  ->first_tool={fmt('first_tool_s')}  ->turn_end={fmt('turn_end_s')}"
            f"  prefill={fmt('prefill_s')} network={fmt('network_s')} model={fmt('model_s')}"
            f" playback={fmt('playback_s')}"
            f"  prompt/total_n={self.usage.get('prompt_n', 'n/a')}/{self.usage.get('total_n', 'n/a')}"
            f"  cached_n={self.usage.get('cached_n', 'n/a')}"
        )

    def flush(self) -> None:
        path = os.environ.get("JARVIS_SPEED_PROFILE")
        if not path:
            return
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(self.record(), ensure_ascii=False) + "\n")
