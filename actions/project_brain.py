"""Project Brain action: inspect, pin/unpin, refresh, list recent, and rollback workspace."""
from __future__ import annotations

import json
from typing import Any


def _push_hud_context(player: Any, snapshot_dict: dict[str, Any] | None) -> None:
    if player is None:
        return
    win = getattr(player, "_win", player)
    setter = getattr(win, "set_project_context", None)
    if callable(setter):
        setter(snapshot_dict)
        return
    native = getattr(win, "_native_hud", None)
    if native is not None and callable(getattr(native, "set_project_context", None)):
        native.set_project_context(snapshot_dict)


def project_brain(parameters: dict[str, Any] | None = None, player=None) -> str:
    from core.project_brain import get_project_brain
    from core.undo import undo_last

    p = parameters or {}
    mode = str(p.get("mode") or "status").strip().casefold()
    brain = get_project_brain()

    if mode == "pin":
        raw_path = str(p.get("path") or "").strip()
        if not raw_path:
            snap = brain.get_snapshot(force_refresh=True, probe_ports=False)
            if snap is None:
                return json.dumps({"ok": False, "error": "Specify 'path' to pin a project workspace."})
            raw_path = snap.root
        try:
            snap = brain.pin(raw_path)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)})
        snap_dict = snap.to_dict()
        _push_hud_context(player, snap_dict)
        return json.dumps({"ok": True, "mode": "pin", "project": snap_dict}, ensure_ascii=False)

    if mode == "unpin":
        brain.unpin()
        _push_hud_context(player, None)
        return json.dumps({"ok": True, "mode": "unpin", "project": None})

    if mode in {"status", "refresh"}:
        snap = brain.get_snapshot(force_refresh=(mode == "refresh"))
        snap_dict = snap.to_dict() if snap is not None else None
        _push_hud_context(player, snap_dict)
        return json.dumps({"ok": True, "mode": mode, "project": snap_dict}, ensure_ascii=False)

    if mode == "list_recent":
        return json.dumps(
            {"ok": True, "mode": "list_recent", "recent": brain.recent_workspaces()},
            ensure_ascii=False,
        )

    if mode == "rollback":
        outcome = undo_last()
        snap = brain.get_snapshot(force_refresh=True, probe_ports=False)
        _push_hud_context(player, snap.to_dict() if snap is not None else None)
        return json.dumps({"ok": True, "mode": "rollback", "result": outcome}, ensure_ascii=False)

    return json.dumps(
        {
            "ok": False,
            "error": f"Unknown mode {mode!r}; use status, pin, unpin, refresh, list_recent, or rollback.",
        }
    )


TOOL = {
    "name": "project_brain",
    "description": (
        "Inspect, pin, unpin, refresh, list recent projects, or rollback the active Dev/Creator workspace."
    ),
    "risk_class": "read",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {
                "type": "STRING",
                "enum": ["status", "pin", "unpin", "refresh", "list_recent", "rollback"],
                "description": "Operation to perform on the active project context.",
            },
            "path": {
                "type": "STRING",
                "description": "Project folder path to pin (for mode='pin').",
            },
        },
        "required": ["mode"],
    },
    "handler": project_brain,
}
