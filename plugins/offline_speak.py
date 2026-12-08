"""Offline text-to-speech file generation through a local Piper binary.

Configure with environment variables (no downloads are performed here):
  JARVIS_PIPER_CLI    path to piper(.exe)
  JARVIS_PIPER_MODEL  path to a .onnx voice model
Audio is written to memory/tts/ and, on Windows, played back unless play=false.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from core.guardrails import trusted_internal_subprocess

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "memory" / "tts"
_MAX_TEXT_CHARS = 2000
_TIMEOUT_SECONDS = 120

PLUGIN = {
    "name": "offline_speak",
    "description": (
        "Synthesize text to a wav file offline with Piper and play it. "
        "Use only when the user explicitly asks for a local/offline voice."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING", "description": "Text to speak"},
            "play": {"type": "BOOLEAN", "description": "Play the audio, default true"},
        },
        "required": ["text"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        cli = os.environ.get("JARVIS_PIPER_CLI", "")
        model = os.environ.get("JARVIS_PIPER_MODEL", "")
        if not (cli and model and Path(cli).is_file() and Path(model).is_file()):
            return (
                "Sir, Piper is not configured: set JARVIS_PIPER_CLI "
                "and JARVIS_PIPER_MODEL to existing files."
            )
        text = str(parameters.get("text", "")).strip()[:_MAX_TEXT_CHARS]
        if not text:
            return "Sir, there is no text to speak."
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUTPUT_DIR / f"piper_{int(time.time() * 1000)}.wav"
        creation = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with trusted_internal_subprocess():
            done = subprocess.run(
                [cli, "--model", model, "--output_file", str(out)],
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_SECONDS,
                **creation,
            )
        if done.returncode != 0 or not out.is_file():
            return f"Sir, Piper failed with exit code {done.returncode}."
        if parameters.get("play", True) is not False and os.name == "nt":
            import winsound

            winsound.PlaySound(str(out), winsound.SND_FILENAME | winsound.SND_ASYNC)
        return f"Audio generated: {out}"
    except subprocess.TimeoutExpired:
        return "Sir, speech synthesis timed out."
    except Exception as exc:
        return f"Sir, offline_speak failed: {exc}"
