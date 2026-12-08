import subprocess
import sys

from plugins import offline_speak, offline_transcribe


def test_unconfigured_binaries_return_spoken_error(monkeypatch):
    for var in ("JARVIS_WHISPER_CLI", "JARVIS_WHISPER_MODEL", "JARVIS_PIPER_CLI", "JARVIS_PIPER_MODEL"):
        monkeypatch.delenv(var, raising=False)
    assert "not configured" in offline_transcribe.run({"audio_path": "x.wav"})
    assert "not configured" in offline_speak.run({"text": "hi"})


def test_transcribe_runs_configured_binary(tmp_path, monkeypatch):
    fake = tmp_path / "cli.py"
    fake.write_text("print('hello world')", encoding="utf-8")
    model = tmp_path / "m.bin"
    model.write_bytes(b"x")
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")
    monkeypatch.setenv("JARVIS_WHISPER_CLI", str(fake))
    monkeypatch.setenv("JARVIS_WHISPER_MODEL", str(model))
    real_run = subprocess.run

    def run_with_python(command, **kwargs):
        return real_run([sys.executable, *command], **kwargs)

    monkeypatch.setattr(offline_transcribe.subprocess, "run", run_with_python)
    assert offline_transcribe.run({"audio_path": str(audio)}) == "hello world"
