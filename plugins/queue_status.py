"""queue_status: tells Gemini Live what is in the central background job queue (core/task_queue.py)."""

from __future__ import annotations

import json

PLUGIN = {
    "name": "queue_status",
    "description": (
        "Reports the central background job queue: how many jobs are running and waiting (swarm runs, plugin "
        "creation, memory indexing...), each with progress %, elapsed time and current step. Use it when the "
        "user asks how many jobs are in the queue or what Jarvis is working on. Read the `message` field aloud. "
        "action='cancel' with job_id stops a waiting or running job."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status (default) | cancel"},
            "job_id": {"type": "STRING", "description": "Job id (e.g. job-3) or project name, for action='cancel'."},
        },
        "required": [],
    },
    "sandboxed": False,
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import task_queue

    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    manager = task_queue.get_job_manager()
    if action == "cancel":
        ref = str(params.get("job_id") or "").strip()
        if not ref:
            return json.dumps({"ok": False, "error": "job_id is required"})
        cancelled = manager.cancel_job(ref)
        return json.dumps({"ok": cancelled, "job_id": ref,
                           "message": f"Lavoro {ref} annullato." if cancelled else f"Nessun lavoro attivo chiamato {ref}."},
                          ensure_ascii=False)
    snapshot = manager.snapshot()
    return json.dumps(dict(snapshot, message=task_queue.describe_queue(snapshot)), ensure_ascii=False)
