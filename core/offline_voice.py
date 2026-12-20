"""Offline voice readiness: is the whole speech chain (Whisper STT -> local LLM -> Piper TTS) usable with no cloud?

``check`` only looks (installed packages, files on disk, a loopback call to Ollama); it never downloads or loads a
model. ``prepare`` is the one-time, user-requested download of the missing models.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any

DEFAULT_WHISPER_MODEL = "base"
DEFAULT_PIPER_VOICE = "it_IT-paola-medium"
OLLAMA_TIMEOUT = 1.5


def _hf_roots() -> list[Path]:
    roots = []
    for var in ("HUGGINGFACE_HUB_CACHE", "HF_HUB_CACHE"):
        if os.environ.get(var):
            roots.append(Path(os.environ[var]))
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]) / "hub")
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    return roots


def whisper_model_cached(model: str = DEFAULT_WHISPER_MODEL, download_root: str | None = None) -> bool:
    """True when the faster-whisper weights for ``model`` are already on disk."""
    roots = [Path(download_root)] if download_root else _hf_roots()
    for root in roots:
        for repo in (f"models--Systran--faster-whisper-{model}", f"models--guillaumekln--faster-whisper-{model}"):
            snapshots = root / repo / "snapshots"
            try:
                if snapshots.is_dir() and any(snapshots.glob("*/model.bin")):
                    return True
            except OSError:
                continue
    return False


def _stt(model: str, download_root: str | None) -> dict[str, Any]:
    if find_spec("faster_whisper") is None:
        return {"ready": False, "detail": "faster-whisper is not installed",
                "fix": "pip install faster-whisper"}
    if not whisper_model_cached(model, download_root):
        return {"ready": False, "detail": f"Whisper model '{model}' is not downloaded yet",
                "fix": "action='prepare' downloads it once (about 150 MB)"}
    return {"ready": True, "detail": f"Whisper '{model}' is on disk"}


def _tts(voice: str) -> dict[str, Any]:
    system = bool(find_spec("pyttsx3"))
    if find_spec("piper") is None:
        fix = "pip install piper-tts"
        detail = "Piper is not installed"
        if system:
            detail += "; the offline Windows system voice (pyttsx3) can be used meanwhile"
        return {"ready": False, "detail": detail, "fix": fix, "fallback_system_voice": system}
    try:
        from providers import tts_piper
        voices = tts_piper.installed()
    except Exception as exc:  # a broken provider module must not break the diagnosis
        return {"ready": False, "detail": f"Piper provider failed to load: {type(exc).__name__}",
                "fix": "check the Piper installation"}
    if not voices:
        return {"ready": False, "detail": "no Piper voice is downloaded yet",
                "fix": f"action='prepare' downloads '{voice}' once (about 60 MB)", "voices": []}
    return {"ready": True, "detail": f"{len(voices)} Piper voice(s): {', '.join(voices[:3])}", "voices": voices}


def _llm(urlopen: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    base = os.environ.get("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        with urlopen(f"{base}/api/tags", timeout=OLLAMA_TIMEOUT) as response:
            models = [m.get("name", "") for m in json.loads(response.read().decode("utf-8")).get("models", [])]
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return {"ready": False, "detail": f"Ollama does not answer on {base}",
                "fix": "install Ollama, start it and pull a model (e.g. ollama pull llama3.2)"}
    if not models:
        return {"ready": False, "detail": "Ollama is running but has no model",
                "fix": "ollama pull llama3.2"}
    return {"ready": True, "detail": f"Ollama with {len(models)} model(s): {', '.join(models[:3])}"}


def check(model: str = DEFAULT_WHISPER_MODEL, voice: str = DEFAULT_PIPER_VOICE, download_root: str | None = None,
          urlopen: Callable[..., Any] = urllib.request.urlopen) -> dict[str, Any]:
    parts = {"stt": _stt(model, download_root), "tts": _tts(voice), "llm": _llm(urlopen)}
    labels = {"stt": "ascolto (Whisper)", "tts": "voce (Piper)", "llm": "cervello locale (Ollama)"}
    missing = [labels[k] for k, v in parts.items() if not v["ready"]]
    ready = not missing
    message = ("La voce 100% offline è pronta: ascolto, cervello e voce funzionano senza cloud."
               if ready else "Voce offline non ancora pronta. Manca: " + ", ".join(missing) + ".")
    return {"ok": True, "ready": ready, "components": parts, "message": message,
            "steps": [v["fix"] for v in parts.values() if not v["ready"]]}


def prepare(model: str = DEFAULT_WHISPER_MODEL, voice: str = DEFAULT_PIPER_VOICE, download_root: str | None = None,
            report: Callable[[float, str], None] | None = None) -> dict[str, Any]:
    """Download the missing Whisper model and Piper voice (network, once). Never installs packages."""
    say = report or (lambda _p, _s: None)
    done: list[str] = []
    problems: list[str] = []

    say(5, f"Whisper '{model}'")
    if find_spec("faster_whisper") is None:
        problems.append("faster-whisper is not installed (pip install faster-whisper)")
    elif whisper_model_cached(model, download_root):
        done.append(f"Whisper '{model}' already on disk")
    else:
        try:
            from faster_whisper.utils import download_model
            download_model(model, cache_dir=download_root)
            done.append(f"Whisper '{model}' downloaded")
        except Exception as exc:
            problems.append(f"Whisper download failed: {type(exc).__name__}: {str(exc)[:120]}")

    say(55, f"Piper voice '{voice}'")
    if find_spec("piper") is None:
        problems.append("piper-tts is not installed (pip install piper-tts)")
    else:
        try:
            from providers import tts_piper
            if voice in tts_piper.installed():
                done.append(f"Piper voice '{voice}' already on disk")
            else:
                tts_piper.download(voice)
                done.append(f"Piper voice '{voice}' downloaded")
        except Exception as exc:
            problems.append(f"Piper voice download failed: {type(exc).__name__}: {str(exc)[:120]}")

    say(100, "controllo finale")
    return {"ok": not problems, "done": done, "problems": problems}
