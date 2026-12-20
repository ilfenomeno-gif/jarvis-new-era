"""offline_voice: checks (and prepares) the 100% offline voice chain: Whisper listening, Ollama brain, Piper voice."""

from __future__ import annotations

import json

PLUGIN = {
    "name": "offline_voice",
    "description": (
        "Reports whether Jarvis can listen, think and speak completely offline (Whisper + local Ollama model + "
        "Piper voice) and what is missing. Use it when the user asks about offline / local voice. Read the "
        "`message` field aloud and mention `steps`. action='prepare' downloads the missing Whisper model and "
        "Piper voice once (about 200 MB, runs in the background queue); only do it when the user agrees."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status (default) | prepare"},
            "whisper_model": {"type": "STRING", "description": "Whisper size, default base (tiny/base/small)."},
            "voice": {"type": "STRING", "description": "Piper voice name, default it_IT-paola-medium."},
        },
        "required": [],
    },
    "sandboxed": False,
}


def _prepare_job(model: str, voice: str) -> str:
    from core import offline_voice, task_queue

    result = offline_voice.prepare(model, voice, report=task_queue.report_progress)
    task_queue.mark_job(ok=result["ok"], error="; ".join(result["problems"]) or None, output="; ".join(result["done"]))
    return json.dumps(result, ensure_ascii=False)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import offline_voice, task_queue

    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    model = str(params.get("whisper_model") or offline_voice.DEFAULT_WHISPER_MODEL).strip()
    voice = str(params.get("voice") or offline_voice.DEFAULT_PIPER_VOICE).strip()
    if action == "status":
        return json.dumps(offline_voice.check(model, voice), ensure_ascii=False)
    if action == "prepare":
        job = task_queue.get_job_manager().enqueue("Offline voice setup", _prepare_job, model, voice,
                                                   kind="offline_voice", key="offline_voice", unique=True)
        task_queue.track_in_ui(player, job.key)
        return json.dumps({"ok": True, "job_id": job.id, "message":
                           "Scarico in background il modello di ascolto e la voce offline; controlla lo stato dopo."},
                          ensure_ascii=False)
    return json.dumps({"ok": False, "error": f"unknown action '{action}'", "actions": ["status", "prepare"]})
