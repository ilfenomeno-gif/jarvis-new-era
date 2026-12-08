"""Offline speech-to-text through a local whisper.cpp binary.

Configure with environment variables (no downloads are performed here):
  JARVIS_WHISPER_CLI    path to whisper-cli(.exe)
  JARVIS_WHISPER_MODEL  path to a ggml model file
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from core.guardrails import trusted_internal_subprocess

_TIMEOUT_SECONDS = 300
_MAX_CHARS = 6000

PLUGIN = {
    "name": "offline_transcribe",
    "description": (
        "Transcribe a local audio file (wav) to text offline with whisper.cpp. "
        "Use when the user asks to transcribe a recording or voice memo file."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "audio_path": {"type": "STRING", "description": "Path of the wav file"},
            "language": {"type": "STRING", "description": "Language code, default 'auto'"},
        },
        "required": ["audio_path"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        cli = os.environ.get("JARVIS_WHISPER_CLI", "")
        model = os.environ.get("JARVIS_WHISPER_MODEL", "")
        if not (cli and model and Path(cli).is_file() and Path(model).is_file()):
            return (
                "Sir, whisper.cpp is not configured: set JARVIS_WHISPER_CLI "
                "and JARVIS_WHISPER_MODEL to existing files."
            )
        audio = Path(str(parameters.get("audio_path", ""))).expanduser()
        if not audio.is_file():
            return f"Sir, audio file not found: {audio}"
        language = str(parameters.get("language") or "auto")
        command = [cli, "-m", model, "-f", str(audio), "-l", language, "-nt"]
        creation = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with trusted_internal_subprocess():
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_SECONDS,
                **creation,
            )
        if done.returncode != 0:
            return f"Sir, whisper.cpp failed with exit code {done.returncode}."
        text = done.stdout.strip()
        return text[:_MAX_CHARS] if text else "Sir, the transcription is empty."
    except subprocess.TimeoutExpired:
        return "Sir, the transcription timed out."
    except Exception as exc:
        return f"Sir, offline_transcribe failed: {exc}"
