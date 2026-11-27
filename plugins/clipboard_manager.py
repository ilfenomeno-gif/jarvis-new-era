"""
JARVIS plugin: gestione appunti di sistema (clipboard).

Permette di leggere i metadati sicuri degli appunti (senza esporre testo grezzo
o segreti al modello cloud), scrivere o svuotare la clipboard di sistema.
"""

from __future__ import annotations

import contextlib
import hashlib

from core import clipboard as core_clipboard
from core.clipboard_intelligence import classify
from core.guardrails import redact_sensitive

PLUGIN = {
    "name": "clipboard_manager",
    "description": (
        "Gestisce gli appunti (clipboard) del sistema operativo in sicurezza. "
        "Usare action='read' per ispezionare tipo e lunghezza senza esporre segreti, "
        "action='write' con 'text' per copiare un testo negli appunti, "
        "oppure action='clear' per svuotarli."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Una tra: 'read', 'write', 'clear'.",
            },
            "text": {
                "type": "STRING",
                "description": "Il testo da copiare negli appunti. Richiesto solo se action='write'.",
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action", "")).strip().lower()
    text = parameters.get("text", "")

    try:
        if action == "read":
            content = core_clipboard.get()
            if not content:
                result_text = "Gli appunti sono attualmente vuoti."
            else:
                kind = classify(content)
                digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:8]
                was_redacted = redact_sensitive(content) != content
                redaction_note = " (rilevati dati sensibili oscurati)" if was_redacted else ""
                result_text = (
                    f"Gli appunti contengono dati non vuoti (tipo: {kind}, "
                    f"{len(content)} caratteri, sha256: {digest}){redaction_note}. "
                    "Per privacy e sicurezza il contenuto grezzo non viene inviato al modello cloud."
                )

        elif action == "write":
            if not isinstance(text, str) or not text.strip():
                return "Sir, deve specificare il testo da copiare negli appunti."
            core_clipboard.set(text)
            result_text = "Testo copiato negli appunti."

        elif action == "clear":
            core_clipboard.set("")
            result_text = "Appunti svuotati."

        else:
            return f"Sir, azione '{action}' non riconosciuta. Usare read, write o clear."

    except Exception as e:
        return f"Sir, non riesco ad accedere agli appunti di sistema: {e}"

    if player:
        with contextlib.suppress(Exception):
            player.write_log("JARVIS: Operazione appunti completata.")
    return result_text
