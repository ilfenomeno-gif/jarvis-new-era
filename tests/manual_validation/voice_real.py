"""Manual validation of the offline voice chain with REAL models (Whisper base, Piper it_IT-paola, Ollama).

Run from the repo root:  .venv\\Scripts\\python.exe tests\\manual_validation\\voice_real.py <scenario>
Scenarios: status | tts | stt | latency | ollama_down | disk
There is no microphone in the validation session, so the "recording" is Piper's own audio (a closed loop).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core import offline_voice  # noqa: E402
from providers import audio  # noqa: E402
from providers.stt_whisper import WhisperSTT  # noqa: E402
from providers.tts_piper import PiperTTS  # noqa: E402

VOICE = offline_voice.DEFAULT_PIPER_VOICE
PHRASES = {
    "short": "Ciao, sono Jarvis.",
    "complex": ("Per favore, controlla se la compilazione del progetto è andata a buon fine, "
                "e se ci sono errori nel registro, riassumili in tre punti."),
    "english": "Please open the browser and search for the weather forecast in Rome.",
}


async def _synth(text: str) -> bytes:
    tts = PiperTTS({"voice": VOICE})
    return b"".join([chunk async for chunk in tts.speak(text)])


def _wav(pcm: bytes, rate: int) -> Path:
    path = Path(tempfile.mkdtemp()) / "voice_probe.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return path


def scenario_status() -> dict:
    t0 = time.perf_counter()
    result = offline_voice.check()
    result["seconds"] = round(time.perf_counter() - t0, 2)
    return result


def scenario_tts() -> dict:
    t0 = time.perf_counter()
    pcm = asyncio.run(_synth(PHRASES["short"]))
    took = time.perf_counter() - t0
    seconds = len(pcm) / (audio.SPEAKER_RATE * 2)
    path = _wav(pcm, audio.SPEAKER_RATE)
    import winsound

    winsound.PlaySound(str(path), winsound.SND_FILENAME)  # audible check for whoever is at the PC
    peak = max(abs(int.from_bytes(pcm[i:i + 2], "little", signed=True)) for i in range(0, len(pcm), 2))
    path.unlink(missing_ok=True)
    return {"synth_seconds": round(took, 2), "audio_seconds": round(seconds, 2), "peak_amplitude": peak,
            "rtf": round(took / seconds, 2)}


def scenario_stt() -> dict:
    stt = WhisperSTT({"model": "base", "language": ""})
    out = {}
    t0 = time.perf_counter()
    asyncio.run(stt.warmup())
    out["load_and_warmup_s"] = round(time.perf_counter() - t0, 2)
    for key, text in PHRASES.items():
        pcm = asyncio.run(_synth(text))
        t0 = time.perf_counter()
        heard = asyncio.run(stt.transcribe(pcm, sample_rate=audio.SPEAKER_RATE))
        out[key] = {"said": text, "heard": heard, "seconds": round(time.perf_counter() - t0, 2),
                    "language": stt.detected_language}
        stt.detected_language = ""
    return out


def scenario_latency() -> dict:
    """STT -> local LLM -> TTS, each timed on the same short exchange."""
    stt = WhisperSTT({"model": "base", "language": "it"})
    asyncio.run(stt.warmup())
    pcm = asyncio.run(_synth("Che ore sono a Roma?"))
    t0 = time.perf_counter()
    heard = asyncio.run(stt.transcribe(pcm, sample_rate=audio.SPEAKER_RATE))
    t_stt = time.perf_counter() - t0

    body = json.dumps({"model": "qwen2.5-coder:7b", "stream": False, "options": {"num_predict": 40},
                       "messages": [{"role": "user", "content": heard + " Rispondi in una frase breve."}]}).encode()
    request = urllib.request.Request("http://127.0.0.1:11434/api/chat", body, {"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(request, timeout=180) as response:
        reply = json.loads(response.read())["message"]["content"]
    t_llm = time.perf_counter() - t0

    t0 = time.perf_counter()
    first = None

    async def speak():
        nonlocal first
        tts = PiperTTS({"voice": VOICE})
        async for _chunk in tts.speak(reply):
            first = first or time.perf_counter() - t0

    asyncio.run(speak())
    t_tts = time.perf_counter() - t0
    return {"heard": heard, "reply": reply[:160], "stt_s": round(t_stt, 2), "llm_s": round(t_llm, 2),
            "tts_first_chunk_s": round(first or 0, 2), "tts_total_s": round(t_tts, 2),
            "end_to_end_to_first_audio_s": round(t_stt + t_llm + (first or 0), 2)}


def scenario_ollama_down() -> dict:
    os.environ["JARVIS_OLLAMA_URL"] = "http://127.0.0.1:9"  # nothing listens here
    result = offline_voice.check()
    return {"ready": result["ready"], "llm": result["components"]["llm"],
            "stt_ready": result["components"]["stt"]["ready"], "tts_ready": result["components"]["tts"]["ready"],
            "message": result["message"], "steps": result["steps"]}


def scenario_disk() -> dict:
    def size(path: Path) -> int:
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.exists() else 0

    whisper = next((r / "models--Systran--faster-whisper-base" for r in offline_voice._hf_roots()
                    if (r / "models--Systran--faster-whisper-base").exists()), Path("missing"))
    from providers.tts_piper import _VOICE_DIR

    return {"whisper_base_mb": round(size(whisper) / 1e6, 1), "piper_voice_mb": round(size(_VOICE_DIR) / 1e6, 1)}


if __name__ == "__main__":
    print(json.dumps(globals()[f"scenario_{sys.argv[1]}"](), ensure_ascii=False, default=str))
