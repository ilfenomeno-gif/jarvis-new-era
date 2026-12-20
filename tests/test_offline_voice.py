"""Offline voice readiness and one-time preparation: no real network, no real model."""
from __future__ import annotations

import json
import sys
import types
import urllib.error

import pytest

from core import offline_voice as ov
from plugins import offline_voice as plugin


class _Resp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._raw


def _ollama(models):
    return lambda url, timeout=None: _Resp({"models": [{"name": m} for m in models]})


def _down(url, timeout=None):
    raise urllib.error.URLError("refused")


@pytest.fixture
def ready_env(monkeypatch):
    monkeypatch.setattr(ov, "find_spec", lambda name: object())
    monkeypatch.setattr(ov, "whisper_model_cached", lambda model, root=None: True)
    fake = types.SimpleNamespace(installed=lambda: ["it_IT-paola-medium"], download=lambda voice: None)
    monkeypatch.setitem(sys.modules, "providers.tts_piper", fake)
    monkeypatch.setattr("providers.tts_piper", fake, raising=False)
    return fake


def test_whisper_model_cached_reads_snapshot(tmp_path):
    assert not ov.whisper_model_cached("base", str(tmp_path))
    snap = tmp_path / "models--Systran--faster-whisper-base" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    assert not ov.whisper_model_cached("base", str(tmp_path))
    (snap / "model.bin").write_bytes(b"x")
    assert ov.whisper_model_cached("base", str(tmp_path))
    assert not ov.whisper_model_cached("small", str(tmp_path))


def test_check_all_ready(ready_env):
    result = ov.check(urlopen=_ollama(["llama3.2"]))
    assert result["ready"] is True
    assert result["steps"] == []
    assert "offline" in result["message"]


def test_check_reports_every_missing_piece(monkeypatch):
    monkeypatch.setattr(ov, "find_spec", lambda name: None)
    result = ov.check(urlopen=_down)
    assert result["ready"] is False
    assert all(not part["ready"] for part in result["components"].values())
    assert len(result["steps"]) == 3
    for label in ("Whisper", "Piper", "Ollama"):
        assert label in result["message"]


def test_check_ollama_down_or_empty(ready_env):
    down = ov.check(urlopen=_down)
    assert down["components"]["llm"]["ready"] is False
    assert down["components"]["stt"]["ready"] and down["components"]["tts"]["ready"]
    empty = ov.check(urlopen=_ollama([]))
    assert empty["components"]["llm"]["ready"] is False
    assert "no model" in empty["components"]["llm"]["detail"]


def test_check_piper_without_voice(ready_env, monkeypatch):
    monkeypatch.setattr(ready_env, "installed", lambda: [])
    tts = ov.check(urlopen=_ollama(["m"]))["components"]["tts"]
    assert tts["ready"] is False
    assert "prepare" in tts["fix"]


def test_prepare_downloads_missing_and_never_pip_installs(ready_env, monkeypatch):
    calls = []
    monkeypatch.setattr(ov, "whisper_model_cached", lambda model, root=None: False)
    utils = types.SimpleNamespace(download_model=lambda model, cache_dir=None: calls.append(("whisper", model)))
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
    monkeypatch.setattr(ready_env, "installed", lambda: [])
    monkeypatch.setattr(ready_env, "download", lambda voice: calls.append(("piper", voice)))
    popen = []
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: popen.append(a))
    progress = []
    result = ov.prepare(report=lambda p, s: progress.append(p))
    assert result["ok"] is True and not result["problems"]
    assert calls == [("whisper", "base"), ("piper", "it_IT-paola-medium")]
    assert progress[-1] == 100
    assert popen == []


def test_prepare_skips_what_is_already_there(ready_env, monkeypatch):
    monkeypatch.setattr(ready_env, "download", lambda voice: pytest.fail("must not download"))
    result = ov.prepare()
    assert result["ok"] is True
    assert all("already on disk" in line for line in result["done"])


def test_prepare_collects_failures(ready_env, monkeypatch):
    monkeypatch.setattr(ov, "whisper_model_cached", lambda model, root=None: False)

    def boom(model, cache_dir=None):
        raise OSError("offline")

    monkeypatch.setitem(sys.modules, "faster_whisper.utils", types.SimpleNamespace(download_model=boom))
    monkeypatch.setattr(ready_env, "installed", lambda: [])
    monkeypatch.setattr(ready_env, "download", lambda voice: (_ for _ in ()).throw(RuntimeError("no net")))
    result = ov.prepare()
    assert result["ok"] is False
    assert len(result["problems"]) == 2
    assert "OSError" in result["problems"][0] and "RuntimeError" in result["problems"][1]


def test_plugin_status_and_unknown_action(monkeypatch):
    monkeypatch.setattr(ov, "check", lambda model, voice: {"ok": True, "ready": False, "message": "m", "steps": []})
    assert json.loads(plugin.run({}))["message"] == "m"
    bad = json.loads(plugin.run({"action": "nope"}))
    assert bad["ok"] is False and "prepare" in bad["actions"]


def test_plugin_prepare_enqueues_one_unique_job(monkeypatch):
    from core import task_queue

    seen = {}

    class FakeManager:
        def enqueue(self, name, func, *args, **kwargs):
            seen.update(name=name, func=func, args=args, kwargs=kwargs)
            return types.SimpleNamespace(id="job1", key="offline_voice")

    monkeypatch.setattr(task_queue, "get_job_manager", lambda: FakeManager())
    monkeypatch.setattr(task_queue, "track_in_ui", lambda player, key: seen.update(tracked=key))
    out = json.loads(plugin.run({"action": "prepare", "whisper_model": "tiny"}))
    assert out["ok"] is True and out["job_id"] == "job1"
    assert seen["func"] is plugin._prepare_job
    assert seen["args"] == ("tiny", ov.DEFAULT_PIPER_VOICE)
    assert seen["kwargs"]["unique"] is True
    assert seen["tracked"] == "offline_voice"


def test_swarm_policy_mentions_offline_voice():
    import main

    assert "offline_voice" in main.SWARM_POLICY


def test_warmup_does_not_seed_the_voice_language():
    import asyncio

    from providers.stt_whisper import WhisperSTT

    stt = WhisperSTT({})

    async def ready(log=None):
        return None

    def fake_transcribe(samples):
        stt._accept_language("en", 0.5, "")  # what Whisper does with a tenth of a second of silence
        return ""

    stt._ensure_model = ready
    stt._transcribe_blocking = fake_transcribe
    asyncio.run(stt.warmup())
    assert stt.detected_language == ""
    stt.detected_language = "it"
    asyncio.run(stt.warmup())
    assert stt.detected_language == "it"
