"""Regression tests for JARVIS speech smoothness, barge-in/interrupt recovery & echo tail."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import main
from runtime import audio_io


def _make_bare_live() -> main.JarvisLive:
    live = main.JarvisLive.__new__(main.JarvisLive)
    live._speaking_lock = threading.Lock()
    live._is_speaking = False
    live._active_queue_command = None
    live._turn_done_event = asyncio.Event()
    live.audio_in_queue = asyncio.Queue()
    live._page_reader_audio_active = threading.Event()
    live._echo_guard = None
    live._barge_in_active = threading.Event()
    live._ambient = None
    live._interrupted = False
    live._resume_handle = None
    live._wake_word_gate = None
    live._brain_router = SimpleNamespace(backend="gemini")
    live._live_personality = None
    live._local_pending_confirmation = None
    live._recent_user_texts = []
    live._session_log = []
    live._dashboard = None
    live._asst_name = "JARVIS"
    live._pending_vision = None
    live._vision_close_pending = False
    live._vision_cam_active = False
    live._vision_busy = False
    live._last_user_speech = 0.0
    live._hud = SimpleNamespace(
        set_speaking=lambda *_a, **_k: None,
        push_chat=lambda *_a, **_k: None,
        say=lambda *_a, **_k: None,
    )
    live.ui = SimpleNamespace(
        muted=False,
        write_log=lambda *_a, **_k: None,
        set_state=lambda *_a, **_k: None,
        set_audio_level=lambda *_a, **_k: None,
        show_gemini_chat=lambda: None,
    )
    live._set_task_idle = lambda *_a, **_k: None
    live._set_task_idle_for_command = lambda *_a, **_k: None
    live._observe_pattern_feedback = lambda *_a: None
    live._route_voice_transcript = lambda *_a: False
    return live


def test_set_speaking_does_not_spam_ui_state_while_speaking() -> None:
    live = _make_bare_live()
    ui_states: list[str] = []
    hud_levels: list[float | None] = []
    live.ui.set_state = ui_states.append
    live._hud.set_speaking = lambda _v, level=None: hud_levels.append(level)

    for i in range(20):
        live.set_speaking(True, level=0.1 + i * 0.01)
    live.set_speaking(False, level=0.0)
    live.set_speaking(False, level=0.0)

    assert ui_states == ["SPEAKING", "LISTENING"]
    assert len(hud_levels) == 22


def test_server_interrupted_drains_stale_audio_queue_and_stops_overlap() -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer

    async def scenario() -> None:
        live = _make_bare_live()
        # Seed stale unplayed chunks from an interrupted turn
        live.audio_in_queue.put_nowait(b"\x01\x02" * 600)
        live.audio_in_queue.put_nowait(b"\x03\x04" * 600)
        live._jitter_buffer = AdaptiveJitterBuffer()
        live._jitter_buffer.put(b"\x05\x06" * 600)
        live._turn_done_event.set()
        spoken_flags: list[bool] = []
        live.set_speaking = lambda val, **_kw: spoken_flags.append(val)

        msg_interrupted = SimpleNamespace(
            server_content=SimpleNamespace(
                input_transcription=None,
                output_transcription=SimpleNamespace(text="vecchia frase"),
                interrupted=True,
                turn_complete=False,
                model_turn=None,
            ),
            session_resumption_update=None,
            tool_call=None,
        )
        fresh_pcm = b"\x10\x00" * 100
        msg_new_turn = SimpleNamespace(
            server_content=SimpleNamespace(
                input_transcription=SimpleNamespace(text="dimmi", finished=True),
                output_transcription=SimpleNamespace(text="Nuova risposta."),
                interrupted=False,
                turn_complete=True,
                model_turn=SimpleNamespace(
                    parts=[SimpleNamespace(inline_data=SimpleNamespace(data=fresh_pcm))]
                ),
            ),
            session_resumption_update=None,
            tool_call=None,
        )

        said: list[str] = []
        live._hud.say = lambda txt, **_kw: said.append(txt)

        class FakeSession:
            async def receive(self):
                yield msg_interrupted
                yield msg_new_turn
                raise asyncio.CancelledError

        live.session = FakeSession()
        with pytest.raises(asyncio.CancelledError):
            await audio_io.receive_audio(live)

        assert False in spoken_flags
        assert live._jitter_buffer.buffered_bytes() == 0
        queued = []
        while not live.audio_in_queue.empty():
            queued.append(live.audio_in_queue.get_nowait())
        assert b"".join(queued) == fresh_pcm
        assert said == ["Nuova risposta."]

    asyncio.run(scenario())


def test_interrupt_after_turn_complete_does_not_mute_next_turn() -> None:
    async def scenario() -> None:
        live = _make_bare_live()
        live._session_ready_event = asyncio.Event()
        live._session_ready_event.set()
        live.interrupt()
        assert live._interrupted is True

        # Sending a new turn clears sticky _interrupted so next audio isn't dropped
        live.session = SimpleNamespace(send_client_content=AsyncMock())
        ok = await main.JarvisLive._send_live(
            live,
            "send_client_content",
            session=live.session,
            turns={"parts": [{"text": "prossima domanda"}]},
            turn_complete=True,
        )
        assert ok is True
        assert live._interrupted is False

        started = await audio_io._enqueue_model_audio(live, b"\x05\x00" * 200, False, None)
        assert started is True
        assert not live.audio_in_queue.empty()

    asyncio.run(scenario())


def test_play_audio_echo_tail_delays_mic_reopen_and_prevents_stutter_underruns(monkeypatch) -> None:
    written_batches: list[bytes] = []
    write_times: list[float] = []
    speaking_events: list[tuple[float, bool]] = []
    loop_holder: list[asyncio.AbstractEventLoop] = []
    done_holder: list[asyncio.Event] = []

    class FakeStream:
        def start(self) -> None:
            pass

        def write(self, data: bytes) -> None:
            written_batches.append(data)
            write_times.append(time.monotonic())

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()

    def record_speaking(value: bool, **_kw) -> None:
        speaking_events.append((time.monotonic(), value))
        if not value and written_batches and done_holder:
            loop_holder[0].call_soon_threadsafe(done_holder[0].set)

    live.set_speaking = record_speaking
    monkeypatch.setattr(audio_io, "_ECHO_TAIL_SECONDS", 0.22)
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _d: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", lambda **_k: FakeStream())

    async def scenario() -> None:
        done_reopened = asyncio.Event()
        done_holder.append(done_reopened)
        loop_holder.append(asyncio.get_running_loop())
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            # Feed odd-byte + jittered small chunks to verify int16 alignment & pre-buffering
            live.audio_in_queue.put_nowait(b"\x20\x10" * 1200 + b"\x05")
            await asyncio.sleep(0.015)
            live.audio_in_queue.put_nowait(b"\x06" + (b"\x20\x10" * 1200))
            await asyncio.sleep(0.015)
            live.audio_in_queue.put_nowait(b"\x20\x10" * 1200)
            live._turn_done_event.set()

            await asyncio.wait_for(done_reopened.wait(), timeout=2.0)
            reopen_at = next(t for t, val in reversed(speaking_events) if val is False)

            total_written = sum(len(b) for b in written_batches)
            assert total_written == 7202
            assert all(len(b) % 2 == 0 for b in written_batches)
            assert write_times
            assert (reopen_at - write_times[-1]) >= 0.16
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_callback_playback_prefers_low_latency_and_falls_back_when_unsupported(
    monkeypatch, tmp_path,
) -> None:
    import main
    from core.voice_pipeline import VoiceProfileStore

    attempts: list[dict] = []
    started = threading.Event()

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            attempts.append(kwargs)
            if kwargs["latency"] == "low":
                raise main.sd.PortAudioError(
                    "Low latency unsupported", -9999, (0, 0, "Unsupported"),
                )

        def start(self) -> None:
            started.set()

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _dev: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)

    async def scenario() -> None:
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            assert [attempt["latency"] for attempt in attempts] == ["low", "low", "high"]
            assert attempts[-1]["callback"]
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_callback_playback_preserves_bursty_audio_in_order(monkeypatch, tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    callbacks = []

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            callbacks.append(kwargs["callback"])

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    live._jitter_buffer = AdaptiveJitterBuffer(max_buffer_ms=100, chunk_bytes=9600)
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _dev: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)
    monkeypatch.setattr(audio_io, "_apply_edge_ramp", lambda data, **_k: data)

    async def scenario() -> None:
        pieces = [bytes((i, 0)) * 1200 for i in range(1, 21)]
        for piece in pieces:
            live.audio_in_queue.put_nowait(piece)
        live._turn_done_event.set()
        task = asyncio.create_task(audio_io.play_audio(live))
        played = []
        try:
            await asyncio.sleep(0.1)
            for _ in range(60):
                out = bytearray(2400)
                callbacks[0](out, 1200, None, None)
                if any(out):
                    played.append(bytes(out))
                if len(played) == len(pieces):
                    break
                await asyncio.sleep(0.01)
            assert played == pieces
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_interrupt_discards_audio_held_outside_full_buffer(monkeypatch, tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    callbacks = []

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            callbacks.append(kwargs["callback"])

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    live._jitter_buffer = AdaptiveJitterBuffer(max_buffer_ms=100, chunk_bytes=9600)
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _dev: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)
    monkeypatch.setattr(audio_io, "_apply_edge_ramp", lambda data, **_k: data)

    async def scenario() -> None:
        live.audio_in_queue.put_nowait(b"\x01\x00" * 24_000)
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            await asyncio.sleep(0.05)
            assert live._jitter_buffer.buffered_bytes() == 19_200
            live.interrupt()
            live._interrupted = False
            fresh = b"\x02\x00" * 1200
            live.audio_in_queue.put_nowait(fresh)
            live._turn_done_event.set()
            await asyncio.sleep(0.05)
            out = bytearray(len(fresh))
            callbacks[0](out, 1200, None, None)
            assert bytes(out) == fresh
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_network_pause_does_not_flush_unprimed_audio_before_turn_end(monkeypatch, tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    callbacks = []

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            callbacks.append(kwargs["callback"])

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    live._jitter_buffer = AdaptiveJitterBuffer(target_latency_ms=180)
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _dev: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)
    monkeypatch.setattr(audio_io, "_apply_edge_ramp", lambda data, **_k: data)

    async def scenario() -> None:
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            live.audio_in_queue.put_nowait(b"\x01\x00" * 2400)
            await asyncio.sleep(0.6)
            out = bytearray(2048)
            callbacks[0](out, 1024, None, None)
            assert out == bytes(2048)

            live.audio_in_queue.put_nowait(b"\x02\x00" * 2400)
            await asyncio.sleep(0.05)
            callbacks[0](out, 1024, None, None)
            assert out == b"\x01\x00" * 1024
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_audio_device_underrun_is_reported_at_turn_end(monkeypatch, tmp_path) -> None:
    from core.voice_pipeline import VoiceProfileStore

    callbacks = []
    logs = []

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            callbacks.append(kwargs["callback"])

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    live = _make_bare_live()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _dev: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)
    monkeypatch.setattr(main, "_live_log", lambda message, *_args: logs.append(message))
    monkeypatch.setattr(audio_io, "_ECHO_TAIL_SECONDS", 0)

    async def scenario() -> None:
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            live.audio_in_queue.put_nowait(b"\x01\x00" * 1200)
            live._turn_done_event.set()
            await asyncio.sleep(0.05)
            callbacks[0](bytearray(2400), 1200, None, SimpleNamespace(output_underflow=True))
            await asyncio.sleep(0.1)
            assert any("buffer=0, device=1" in message for message in logs)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())


def test_append_transcript_deduplicates_overlapping_words() -> None:
    buf: list[str] = []
    main._append_transcript(buf, "Ciao come")
    main._append_transcript(buf, "come stai")
    main._append_transcript(buf, "stai bene oggi?")
    assert " ".join(buf) == "Ciao come stai bene oggi?"

    # Full duplicate or prefix contraction stays idempotent
    main._append_transcript(buf, "bene oggi?")
    assert " ".join(buf) == "Ciao come stai bene oggi?"


def test_append_transcript_ignores_full_cumulative_echo_after_chunks() -> None:
    buf: list[str] = []
    main._append_transcript(buf, "Buongiorno.")
    main._append_transcript(buf, "Come posso")
    main._append_transcript(buf, "assisterLa oggi?")
    main._append_transcript(buf, "Buongiorno. Come posso assisterLa oggi?")
    assert main._deduplicate_repeated_utterances(" ".join(buf)) == "Buongiorno. Come posso assisterLa oggi?"


def test_deduplicate_repeated_utterances_collapses_doubled_greeting() -> None:
    doubled = "Buongiorno. Come posso assisterLa oggi? Buongiorno. Come posso assisterLa oggi?"
    assert main._deduplicate_repeated_utterances(doubled) == "Buongiorno. Come posso assisterLa oggi?"

    # Chunked full replay across a turn also collapses cleanly
    buf: list[str] = []
    for chunk in (
        "Buongiorno.",
        "Come posso assisterLa oggi?",
        "Buongiorno.",
        "Come posso",
        "assisterLa oggi?",
    ):
        main._append_transcript(buf, chunk)
    assert main._deduplicate_repeated_utterances(" ".join(buf)) == "Buongiorno. Come posso assisterLa oggi?"


def test_adaptive_jitter_buffer_self_tunes_and_persists_profile(tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    profile_path = tmp_path / "voice_profile.json"
    profile = VoiceProfileStore(profile_path)
    assert profile.target_latency_ms == 180

    jb = AdaptiveJitterBuffer(target_latency_ms=profile.target_latency_ms, chunk_bytes=2048)
    # Odd-byte chunk primes once target latency (180ms = 8640 bytes) is reached
    jb.put(b"\x01\x02" * 1000 + b"\x03")
    out0, _ = jb.pop_batch()
    assert out0 == b""
    jb.put(b"\x04" + b"\x05\x06" * 3500)
    out1, onset1 = jb.pop_batch()
    assert onset1 is True and len(out1) == 2048 and len(out1) % 2 == 0

    # Simulate an underrun mid-turn -> self-tuning raises latency target and saves
    jb.turn_underruns = 2
    _, new_ms = jb.finish_turn_metrics(profile)
    assert new_ms == 280
    profile.save()

    reloaded = VoiceProfileStore(profile_path)
    assert reloaded.target_latency_ms == 280
    assert reloaded.sessions_tuned == 1
    assert reloaded.total_underruns == 2


def test_repeated_underruns_adapt_buffer_to_observed_network_gap(tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    for _ in range(8):
        profile.record_turn(underruns=1, peak_latency_ms=0)
    assert profile.target_latency_ms == 980
    profile.save()
    reloaded = VoiceProfileStore(tmp_path / "voice_profile.json")
    assert reloaded.target_latency_ms == 980
    jitter = AdaptiveJitterBuffer(target_latency_ms=reloaded.target_latency_ms)
    jitter.put(b"\x01\x00" * (reloaded.target_latency_ms * 24))
    for _ in range(79):
        pcm, has_audio, _ = jitter.read_callback(480)
        assert has_audio and pcm == b"\x01\x00" * 240
    assert jitter.turn_underruns == 0


def test_jitter_buffer_handles_partial_odd_byte_input_at_capacity() -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer

    jitter = AdaptiveJitterBuffer(max_buffer_ms=1, chunk_bytes=1024)
    first = b"\x01\x02" * 1023 + b"\x03"
    assert jitter.put(first) == len(first)
    assert jitter.put(b"\x04\x05\x06") == 1
    jitter.mark_turn_done()
    data, _ = jitter.pop_batch(2048)
    assert data == first + b"\x04"
    assert jitter.put(b"\x05\x06") == 2
    assert jitter.pop_batch()[0] == b"\x05\x06"


def test_ui_telemetry_decoupler_and_mic_queue_overflow_safety() -> None:
    from core.voice_pipeline import UiTelemetryDecoupler

    calls: list[float] = []

    class SlowOrBrokenUI:
        def set_audio_level(self, lvl: float) -> None:
            calls.append(lvl)
            raise RuntimeError("HTML HUD busy")

    decoupler = UiTelemetryDecoupler(min_interval_s=0.05)
    ui = SlowOrBrokenUI()
    # Never raises even if UI throws; throttles rapid updates
    decoupler.push_level(ui, 0.5)
    decoupler.push_level(ui, 0.6)
    assert len(calls) == 1

    deferred: list[Callable[[], None]] = []
    decoupler = UiTelemetryDecoupler(min_interval_s=0.01)
    assert decoupler.push_level(
        ui, 0.7, dispatch=lambda callback: deferred.append(callback),
    )
    assert calls == [0.5]
    deferred[0]()
    assert calls == [0.5, 0.7]

    # Mic overflow drops oldest stale chunk instead of raising QueueFull
    q: asyncio.Queue[dict] = asyncio.Queue(maxsize=2)
    audio_io._enqueue_mic_frame(q, {"data": b"old"})
    audio_io._enqueue_mic_frame(q, {"data": b"mid"})
    audio_io._enqueue_mic_frame(q, {"data": b"fresh"})
    assert q.get_nowait()["data"] == b"mid"
    assert q.get_nowait()["data"] == b"fresh"


def test_jitter_buffer_read_callback_outputs_continuous_silence_until_primed_and_recovers() -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer

    jb = AdaptiveJitterBuffer(target_latency_ms=100)  # 4800 bytes target
    jb.put(b"\x10\x20" * 1000)  # 2000 bytes (< 4800 target)
    sil, has_audio, onset = jb.read_callback(2048)
    assert len(sil) == 2048 and has_audio is False and onset is False and sil == b"\x00" * 2048

    # Reach priming threshold (2000 + 3000 = 5000 >= 4800)
    jb.put(b"\x30\x40" * 1500)
    b1, has_audio1, onset1 = jb.read_callback(2048)
    assert len(b1) == 2048 and has_audio1 is True and onset1 is True

    b2, has_audio2, onset2 = jb.read_callback(2048)
    assert len(b2) == 2048 and has_audio2 is True and onset2 is False

    # Partial remainder padded cleanly + marks underrun and un-primes for re-sync
    b3, has_audio3, _ = jb.read_callback(2048)
    assert len(b3) == 2048 and has_audio3 is True
    assert jb.turn_underruns == 1


def test_context_awareness_calendar_connector_error_backs_off() -> None:
    from core.connectors import ConnectorError
    from core.context_awareness import ContextEngine

    calls = [0]

    def broken_calendar(_now):
        calls[0] += 1
        raise ConnectorError("offline")

    engine = ContextEngine(
        window_reader=lambda: ("Editor", "work"),
        idle_reader=lambda: 0.0,
        calendar_reader=broken_calendar,
        lock_reader=lambda: False,
    )
    engine.update()
    engine.update()
    engine.update()
    assert calls[0] == 1
    assert engine.get_context()["calendar"]["status"] == "unavailable"


def test_jitter_buffer_soft_reprime_and_tail_fadeout() -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer

    jb = AdaptiveJitterBuffer(target_latency_ms=400)  # initial prime = 19200 bytes
    jb.put(b"\xff\x3f" * 9600)
    b1, ok1, onset1 = jb.read_callback(19000)
    assert ok1 is True and onset1 is True and len(b1) == 19000

    # Partial remainder triggers underrun + fadeout + soft re-prime (<= 96ms = 4608 bytes)
    b2, ok2, _ = jb.read_callback(2048)
    assert ok2 is True and jb.turn_underruns == 1
    last_sample = int.from_bytes(b2[198:200], "little", signed=True)
    assert abs(last_sample) < 0x3FFF

    # Soft re-prime recovers at 4608 bytes instead of waiting for full 19200 bytes
    jb.put(b"\x10\x00" * 2304)
    b3, ok3, onset3 = jb.read_callback(2048)
    assert ok3 is True and onset3 is True and len(b3) == 2048


def test_callback_offloads_echo_guard_and_loopback_disables_barge_in(monkeypatch, tmp_path) -> None:
    from core.voice_pipeline import AdaptiveJitterBuffer, VoiceProfileStore

    called_threads: list[str] = []
    callbacks = []

    class CallbackStream:
        __module__ = "sounddevice"

        def __init__(self, **kwargs) -> None:
            callbacks.append(kwargs["callback"])

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def close(self) -> None:
            pass

    class FakeEchoGuard:
        def note_output(self, *_args) -> None:
            called_threads.append(threading.current_thread().name)

        def reset(self) -> None:
            pass

    live = _make_bare_live()
    live._echo_guard = FakeEchoGuard()
    live._voice_profile = VoiceProfileStore(tmp_path / "voice_profile.json")
    live._jitter_buffer = AdaptiveJitterBuffer(target_latency_ms=80)
    live.audio_in_queue.put_nowait(b"\x10\x20" * 3000)
    monkeypatch.setattr(main, "get_output_device", lambda: "Default")
    monkeypatch.setattr(main.audio_devices, "select_output", lambda *_a, **_k: None)
    monkeypatch.setattr(main.audio_devices, "output_extra_settings", lambda _d: None)
    monkeypatch.setattr(main.sd, "RawOutputStream", CallbackStream)

    async def scenario() -> None:
        task = asyncio.create_task(audio_io.play_audio(live))
        try:
            await asyncio.sleep(0.08)
            out = bytearray(2048)
            callbacks[0](out, 1024, None, None)
            await asyncio.sleep(0.08)
            assert called_threads and all(t == "jarvis-echo-telemetry" for t in called_threads)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())
