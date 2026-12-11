"""screen_vision: Proactive Vision - Jarvis watches the screen (local OCR) and warns the user about visible errors."""

from __future__ import annotations

import json

PLUGIN = {
    "name": "screen_vision",
    "description": (
        "Proactive Vision: while active, Jarvis periodically reads the screen with LOCAL OCR and warns the user "
        "(once, briefly) when it sees an error: a Python traceback, a crash dialog, a failed build/test, a network "
        "error. Nothing is stored or sent anywhere; payment, login and password screens are ignored. Use it only "
        "when the user asks to watch the screen / keep an eye on errors. action='start' REQUIRES consent=true "
        "given by the user in this conversation. action='stop' | 'status'. It stops by itself after max_minutes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | stop | status (default)"},
            "consent": {"type": "BOOLEAN", "description": "start: true only if the user explicitly agreed to be watched."},
            "interval_seconds": {"type": "NUMBER", "description": "start: seconds between scans, 5-60 (default 10)."},
            "max_minutes": {"type": "NUMBER", "description": "start: automatic stop after N minutes, 1-240 (default 30)."},
        },
        "required": [],
    },
    "sandboxed": False,
}


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import screen_vision

    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    if action == "stop":
        out = screen_vision.stop_vision()
        out["message"] = "Visione proattiva fermata."
        return _json(out)
    if action == "status":
        out = screen_vision.vision_status()
        out["message"] = ("Visione proattiva attiva: " + f"{out['scans']} controlli, {out['reported']} avvisi."
                          if out.get("running") else "Visione proattiva non attiva.")
        return _json(out)
    if action != "start":
        return _json({"ok": False, "error": f"unknown action '{action}'", "actions": ["start", "stop", "status"]})
    if params.get("consent") is not True:
        return _json({"ok": False, "error": "explicit_consent_required",
                      "message": "Chiedi all'utente il permesso di guardare lo schermo, poi riprova con consent=true."})
    try:
        interval = float(params.get("interval_seconds") or 10)
        minutes = float(params.get("max_minutes") or screen_vision.DEFAULT_MAX_MINUTES)
    except (TypeError, ValueError):
        return _json({"ok": False, "error": "interval_seconds and max_minutes must be numbers"})
    out = screen_vision.start_vision(interval=interval, max_minutes=minutes)
    if out.get("ok"):
        out["message"] = (f"Visione proattiva attiva per {out['minutes_left']:g} minuti: ti avviso se vedo errori. "
                          "Elaborazione locale, nulla viene salvato.")
    return _json(out)
