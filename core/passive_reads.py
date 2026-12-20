"""Passive, read-only tool calls that never need human confirmation or a policy block."""
from __future__ import annotations

# tool -> actions that only read state (None = every action of the tool is read-only)
_PASSIVE_ACTIONS: dict[str, frozenset[str] | None] = {
    "chrome_reader": None,
    "screen_control": frozenset({"capture"}),
}


def is_passive_read(name: str, args: dict | None = None) -> bool:
    if name not in _PASSIVE_ACTIONS:
        return False
    allowed = _PASSIVE_ACTIONS[name]
    if allowed is None:
        return True
    action = str((args or {}).get("action") or "capture").strip().casefold()
    return action in allowed
