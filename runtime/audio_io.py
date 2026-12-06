"""Microphone capture, live receive loop, and speaker playback extracted from main.py."""

from __future__ import annotations

import asyncio
import logging
import math
import re
import threading
import time
import traceback
from contextlib import suppress
from datetime import datetime

import numpy as np

from runtime import get_main_module as _main

_ECHO_TAIL_SECONDS = 0.35
_FADE_IN_SAMPLES = 96
_PREBUFFER_TARGET_BYTES = 14_400
_MAX_BATCH_BYTES = 19_200


def _drain_audio_queue(live) -> int:
    """Discard any buffered audio chunks cleanly without raising."""
    q = getattr(live, "audio_in_queue", None)
    if q is None:
        return 0
    drained = 0
    while True:
        try:
            q.get_nowait()
            drained += 1
        except Exception:
            break
    return drained


def _apply_edge_ramp(pcm_bytes: bytes, *, fade_in: bool = False) -> bytes:
    """Apply a subtle ~4 ms fade-in ramp at speech onset to prevent WASAPI clicks."""
    if not fade_in or len(pcm_bytes) < 4:
        return pcm_bytes
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    samples = np.frombuffer(pcm_bytes[:usable], dtype=np.int16)
    ramp_len = min(_FADE_IN_SAMPLES, samples.shape[0])
    if ramp_len <= 1:
        return pcm_bytes[:usable]
    out = samples.copy()
    ramp = np.linspace(0.0, 1.0, num=ramp_len, endpoint=True, dtype=np.float32)
    out[:ramp_len] = np.rint(out[:ramp_len].astype(np.float32) * ramp).astype(np.int16)
    return out.tobytes()


def _resample_int16(frame, src_rate: int, dst_rate: int):
    """Linearly resample an int16 mono/column frame from ``src_rate`` to ``dst_rate``."""
    arr = np.asarray(frame)
    if src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate or arr.size == 0:
        return arr
    mono = arr[:, 0] if arr.ndim > 1 else arr.reshape(-1)
    n = mono.shape[0]
    dst_len = max(1, int(round(n * dst_rate / src_rate)))
    x_old = np.linspace(0.0, 1.0, num=n, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    resampled = np.interp(x_new, x_old, mono.astype(np.float32))
    out = np.clip(np.rint(resampled), -32768, 32767).astype(np.int16)
    return out[:, None]


def _init_listen_gates(live) -> tuple[bool, object | None, object | None]:
    from memory.config_manager import (
        get_full_duplex_enabled,
        get_wake_word_enabled,
    )

    wake_word_enabled = get_wake_word_enabled()
    full_duplex_enabled = get_full_duplex_enabled()
    if full_duplex_enabled and not wake_word_enabled:
        from core.echo import EchoGuard, FullDuplexAudioGate

        live._echo_guard = EchoGuard()
        live._duplex_audio_gate = FullDuplexAudioGate()
        live.ui.write_log(
            "SYS: Voice interruption is experimental; test echo behavior "
            "with your microphone and speakers."
        )
    elif full_duplex_enabled:
        live.ui.write_log(
            "ERR: Wake word is active; it takes priority over experimental "
            "full-duplex interruption."
        )

    wake_detector = None
    wake_gate = None
    if wake_word_enabled:
        from core.wake_word import WAKE_PHRASE, WakeWordAudioGate, WakeWordDetector
        from core.wake_word import is_ready as wake_word_is_ready
        from runtime.live_session import spawn_background_task

        loop = asyncio.get_running_loop()
        activation_lock = threading.Lock()

        def on_wake_detected(wake_word):
            if not activation_lock.acquire(blocking=False):
                return

            async def activate():
                try:
                    await live._activate_wake_identity(wake_word, wake_gate)
                except Exception as exc:
                    logging.getLogger("main").exception("Wake identity activation failed")
                    live.ui.write_log(f"ERR: Attivazione vocale non riuscita: {exc}")
                finally:
                    activation_lock.release()

            try:
                loop.call_soon_threadsafe(
                    lambda: spawn_background_task(live, activate(), name="jarvis-wake-activate")
                )
            except RuntimeError as exc:
                activation_lock.release()
                print(f"[WakeWord] Impossibile avviare l'attivazione: {exc}")

        wake_detector = WakeWordDetector(
            on_detect=on_wake_detected,
            logger=lambda message: print(f"[WakeWord] {message}"),
            notify=lambda message: loop.call_soon_threadsafe(live.ui.write_log, f"ERR: {message}"),
        )
        wake_gate = WakeWordAudioGate(wake_detector)
        live._wake_word_gate = wake_gate
        wake_detector._pending_start = (wake_word_is_ready(), WAKE_PHRASE)
    return wake_word_enabled, wake_detector, wake_gate


async def listen_audio(live):
    main = _main()
    main._live_log("[JARVIS] 🎤 Mic started")
    loop = asyncio.get_running_loop()
    wake_word_enabled, wake_detector, wake_gate = _init_listen_gates(live)
    if wake_word_enabled and wake_detector is not None:
        can_start, wake_phrase = getattr(wake_detector, "_pending_start", (False, ""))
        detector_started = await asyncio.to_thread(wake_detector.start) if can_start else False
        if detector_started:
            live.ui.write_log(
                f"SYS: Wake word attivo; dire «{wake_phrase}» per aprire il microfono."
            )
        else:
            wake_detector.stop()
            live.ui.write_log(
                "ERR: Wake word non disponibile; audio PC bloccato verso Gemini. "
                "Usare i comandi testuali o il pulsante di setup."
            )

    voice_clock = [None]
    active_rate = [main.SEND_SAMPLE_RATE]

    def callback(indata, frames, time_info, status):
        if active_rate[0] != main.SEND_SAMPLE_RATE:
            indata = _resample_int16(indata, active_rate[0], main.SEND_SAMPLE_RATE)
        now = time.monotonic()
        captured_at = main._process_voice_frame_time(time_info, status, voice_clock[0], now)
        with live._speaking_lock:
            jarvis_speaking = live._is_speaking
        audio_allowed = not live.ui.muted and not live._phone_active
        voice_capture = getattr(live, "_process_voice_capture", None)
        if voice_capture is not None:
            voice_capture.feed(
                indata,
                allowed=(
                    audio_allowed
                    and not live._dictation_capture.is_recording
                    and (wake_gate is None or not wake_gate.is_armed)
                    and captured_at > 0
                    and getattr(live.ui, "process_voice_keyed_confirmation", False) is True
                    and main.confirm_gate.keyed_interface_active()
                ),
                speaking=jarvis_speaking,
                captured_at=captured_at,
            )

        permitted_frames = ()
        if live._duplex_audio_gate is not None:
            if jarvis_speaking and audio_allowed:
                gate_was_open = live._duplex_audio_gate.is_open
                detected_speech = (
                    True
                    if gate_was_open
                    else live._echo_guard.is_user_speech(
                        indata, main.SEND_SAMPLE_RATE, main._pcm_level(indata),
                    )
                )
                buffered_frames = live._duplex_audio_gate.process(
                    indata, assistant_speaking=True, user_speech=detected_speech,
                )
                if detected_speech and buffered_frames and not gate_was_open:
                    live._begin_barge_in()
                if detected_speech and buffered_frames:
                    try:
                        permitted_frames = tuple(
                            data
                            for frame in buffered_frames
                            for data in main.route_microphone_audio(frame, live._dictation_capture)
                        )
                    except (TypeError, ValueError) as exc:
                        loop.call_soon_threadsafe(
                            live.ui.write_log, f"ERR: Full-duplex audio rejected — {exc}",
                        )
            else:
                live._duplex_audio_gate.reset()

        if not jarvis_speaking and audio_allowed:
            try:
                permitted_frames = main.route_microphone_audio(
                    indata, live._dictation_capture, wake_gate,
                )
            except (TypeError, ValueError) as exc:
                loop.call_soon_threadsafe(
                    live.ui.write_log, f"ERR: Offline dictation audio rejected — {exc}",
                )
                permitted_frames = ()

        for data in permitted_frames:
            loop.call_soon_threadsafe(
                live.out_queue.put_nowait, {"data": data, "mime_type": "audio/pcm"},
            )

        if not jarvis_speaking and audio_allowed:
            with suppress(Exception):
                live.ui.set_audio_level(main._pcm_level(indata))

    try:
        sd = main._lazy("sd")

        def _open_mic(dev, rate: int | None = None):
            sr = int(rate or main.SEND_SAMPLE_RATE)
            blk = (
                main.CHUNK_SIZE
                if sr == main.SEND_SAMPLE_RATE
                else max(256, int(round(main.CHUNK_SIZE * sr / main.SEND_SAMPLE_RATE)))
            )
            active_rate[0] = sr
            return sd.InputStream(
                samplerate=sr,
                channels=main.CHANNELS,
                dtype="int16",
                blocksize=blk,
                device=dev,
                callback=callback,
            )

        mic_name = main.get_input_device()
        mic_dev = main.audio_devices.resolve(mic_name, "input")
        preferred_rate: int | None = None
        if (
            mic_dev is None
            and not (mic_name or "").strip()
            and hasattr(main.audio_devices, "find_preferred_microphone")
        ):
            fallback_mic = main.audio_devices.find_preferred_microphone(main.SEND_SAMPLE_RATE)
            if fallback_mic is not None:
                mic_dev, mic_name, preferred_rate = fallback_mic
                main._live_log(
                    f"[JARVIS] 🎤 System default is Stereo Mix/loopback — using "
                    f"'{mic_name}' ({preferred_rate} Hz)"
                )
                live.ui.write_log(
                    f"SYS: Microfono attivo impostato su '{mic_name}' ({preferred_rate} Hz)."
                )
            elif hasattr(main.audio_devices, "default_input_is_loopback"):
                loopback_name = main.audio_devices.default_input_is_loopback()
                if loopback_name:
                    warn_msg = (
                        f"Nessun microfono fisico attivo rilevato (Windows usa '{loopback_name}'). "
                        "Collega o abilita il microfono (es. USB) nelle impostazioni audio di Windows."
                    )
                    main._live_log(f"[JARVIS] ⚠️  {warn_msg}", logging.WARNING)
                    live.ui.write_log(f"WARN: {warn_msg}")
        elif mic_dev is not None:
            main._live_log(f"[JARVIS] 🎤 Input device: {mic_name}")

        try:
            mic_stream = _open_mic(mic_dev, preferred_rate)
        except Exception as err:
            if mic_dev is None:
                raise
            opened = None
            if preferred_rate is None:
                try:
                    dev_info = sd.query_devices(mic_dev)
                    native_sr = int(round(dev_info.get("default_samplerate") or 0))
                    if native_sr > 0 and native_sr != main.SEND_SAMPLE_RATE:
                        opened = _open_mic(mic_dev, native_sr)
                        main._live_log(
                            f"[JARVIS] 🎤 Input device '{mic_name}' opened at {native_sr} Hz"
                        )
                except Exception:
                    opened = None
            if opened is not None:
                mic_stream = opened
            else:
                main._live_log(
                    f"[JARVIS] ⚠️  Mic '{mic_name}' failed: {err} — using default",
                    logging.WARNING,
                )
                live.ui.write_log(
                    f"SYS: Microphone '{mic_name}' unavailable — using system default."
                )
                mic_stream = _open_mic(None)

        with mic_stream:
            main._live_log("[JARVIS] 🎤 Mic stream open")
            while True:
                before = time.monotonic()
                try:
                    stream_time = float(mic_stream.time)
                    after = time.monotonic()
                    voice_clock[0] = (
                        (before, stream_time)
                        if math.isfinite(stream_time) and after - before < 0.05
                        else None
                    )
                except (AttributeError, TypeError, ValueError, OSError):
                    voice_clock[0] = None
                await asyncio.sleep(0.1)
    except Exception as err:
        main._live_log(f"[JARVIS] ❌ Mic: {err}", logging.ERROR)
        raise
    finally:
        if wake_detector is not None:
            wake_detector.stop()
        live._wake_word_gate = None
        live._duplex_audio_gate = None
        live._echo_guard = None
        if live._dictation_capture.is_recording:
            live._dictation_capture.discard()
            live.ui._win._dictation_result_sig.emit(
                False, "Dictation cancelled because the microphone session ended.",
            )


def _record_input_transcription(live, sc, in_buf: list[str], ambient_handled: bool, response_task_id):
    main = _main()
    if sc and sc.input_transcription and sc.input_transcription.text:
        txt = main._clean_transcript(sc.input_transcription.text)
        if txt:
            live._set_task_idle_for_command(False, response_task_id)
            if not in_buf:
                live._user_turn_id = getattr(live, "_user_turn_id", 0) + 1
            main._append_transcript(in_buf, txt)
            if getattr(sc.input_transcription, "finished", False):
                live._last_user_text = " ".join(in_buf).strip()
            live._last_user_speech = time.monotonic()
            if not ambient_handled:
                ambient_handled = main.JarvisLive._handle_ambient_command(
                    live, " ".join(in_buf).strip(),
                )
    return ambient_handled


async def _enqueue_model_audio(live, audio_data: bytes, output_started: bool, response_task_id) -> bool:
    main = _main()
    if not audio_data or live._brain_router.backend == "local":
        return output_started
    barge_in_active = getattr(live, "_barge_in_active", None)
    ambient = getattr(live, "_ambient", None)
    if (
        (ambient is not None and ambient.is_silent())
        or live._interrupted
        or (barge_in_active is not None and barge_in_active.is_set())
    ):
        return output_started
    live._set_task_idle_for_command(False, response_task_id)
    personality = getattr(live, "_live_personality", None)
    if personality is not None and not output_started:
        nudge = personality.take_nudge()
        if nudge:
            try:
                if live._turn_done_event:
                    live._turn_done_event.clear()
                live.set_speaking(True)
                await asyncio.to_thread(main._speak_personality_nudge, nudge)
            except Exception as exc:
                logging.getLogger("main").exception("Personality nudge failed")
                live.ui.write_log(f"ERR: Transizione vocale non disponibile: {exc}")
            finally:
                live.set_speaking(False)
    output_started = True
    if live._turn_done_event and live._turn_done_event.is_set():
        live._turn_done_event.clear()
    slice_bytes = 2400
    for idx in range(0, len(audio_data), slice_bytes):
        live.audio_in_queue.put_nowait(audio_data[idx : idx + slice_bytes])
    touch = getattr(live, "_touch_active_queue_command", None)
    if callable(touch):
        touch()
    return output_started


def _clear_stale_pending_confirmation(live, full_in: str) -> None:
    pending_confirmation = getattr(live, "_local_pending_confirmation", None)
    live._computer_input_confirmation_available = bool(
        pending_confirmation
        and pending_confirmation.get("name") == "computer_input"
        and live._is_explicit_confirmation(full_in)
    )
    pending_name = pending_confirmation.get("name") if pending_confirmation else None
    pending_registry_action = bool(
        pending_name
        and live._action_requires_confirmation(pending_name, pending_confirmation.get("args"))
    )
    if (
        pending_confirmation
        and (
            pending_name in {"terminal_run", "computer_input", "agent_loop"}
            or pending_registry_action
        )
        and getattr(getattr(live, "_brain_router", None), "backend", None) != "local"
        and not live._is_explicit_confirmation(full_in)
        and not (
            pending_name == "fix_github_issue"
            and pending_confirmation.get("turn_id") == getattr(live, "_user_turn_id", 0)
        )
        and not (
            pending_name == "open_app_via_terminal"
            and re.fullmatch(
                r"(?:no|annulla|cancella|non procedere)(?:\s+.+)?[.!]?",
                full_in.strip(),
                re.IGNORECASE,
            )
        )
    ):
        live._local_pending_confirmation = None


async def _handle_turn_complete(
    live,
    session,
    in_buf: list[str],
    out_buf: list[str],
    ambient_handled: bool,
    response_task_id,
) -> tuple[bool, bool]:
    main = _main()
    from runtime.live_session import spawn_background_task

    barge_in_turn = bool(
        getattr(live, "_barge_in_active", None) and live._barge_in_active.is_set()
    )
    full_in = main._deduplicate_repeated_utterances(" ".join(in_buf).strip())
    local_voice_handled = False
    if full_in:
        live._observe_pattern_feedback(full_in)
        _clear_stale_pending_confirmation(live, full_in)
        live._last_user_text = full_in
        context_engine = getattr(live, "_context_engine", None)
        if context_engine is not None:
            context_engine.record_activity(full_in)
        live._recent_user_texts.append(full_in)
        live.ui.write_log(f"You: {full_in}")
        live._hud.push_chat("user", full_in)
        from core.ui_panels import wants_chat

        if wants_chat(full_in):
            live.ui.show_gemini_chat()
        live._session_log.append(f"User: {full_in}")
        if live._dashboard:
            spawn_background_task(
                live,
                live._dashboard.broadcast({
                    "type": "log",
                    "speaker": "user",
                    "text": full_in,
                    "ts": datetime.now().isoformat(),
                }),
                name="jarvis-dashboard-user-log",
            )
        local_voice_handled = ambient_handled or live._route_voice_transcript(full_in)

    in_buf.clear()
    full_out = main._deduplicate_repeated_utterances(" ".join(out_buf).strip())
    if full_out and getattr(live, "_local_reply_echo_pending", False):
        live._local_reply_echo_pending = False
        full_out = ""
    if full_out and not local_voice_handled and not barge_in_turn:
        live.ui.write_log(f"{live._asst_name}: {full_out}")
        live._hud.say(full_out, speak=False)
        live._session_log.append(f"{live._asst_name}: {full_out}")
        if live._dashboard:
            spawn_background_task(
                live,
                live._dashboard.broadcast({
                    "type": "log",
                    "speaker": "jarvis",
                    "speaker_name": live._asst_name,
                    "text": full_out,
                    "ts": datetime.now().isoformat(),
                }),
                name="jarvis-dashboard-jarvis-log",
            )
    if barge_in_turn and not full_in:
        live._barge_in_active.clear()
    out_buf.clear()

    if live._pending_vision and live.session:
        import base64 as _b64

        img_b, mime_t, question, angle = live._pending_vision
        live._pending_vision = None
        b64 = _b64.b64encode(img_b).decode("ascii")
        print(f"[Vision] 📤 {len(img_b):,} bytes (angle={angle}) → main session")
        try:
            sent = await main.JarvisLive._send_live(
                live,
                "send_client_content",
                session=session,
                task_id=response_task_id,
                turns={"parts": [{"inline_data": {"mime_type": mime_t, "data": b64}}, {"text": question}]},
                turn_complete=True,
            )
        except BaseException:
            live._vision_cam_active = False
            live._vision_close_pending = False
            live._vision_busy = False
            raise
        if not sent:
            live._vision_cam_active = False
            live._vision_close_pending = False
            live._vision_busy = False
            return False, False
        if live._vision_cam_active:
            live._vision_cam_active = False
            live._vision_close_pending = True
        else:
            live._vision_busy = False
    elif live._vision_close_pending:
        live._vision_close_pending = False
        live._vision_busy = False

        async def _cam_close():
            await asyncio.sleep(2.0)
            live.ui.stop_camera_stream()

        spawn_background_task(live, _cam_close(), name="jarvis-cam-close")

    return False, True


async def receive_audio(live):
    main = _main()
    ConnectionClosed = main._lazy("ConnectionClosed")
    main._live_log("[JARVIS] 👂 Recv started")
    out_buf: list[str] = []
    in_buf: list[str] = []
    output_started = False
    ambient_handled = False
    session = live.session

    from core.voice_transport import live_audio_data

    try:
        while True:
            async for response in session.receive():
                sc = response.server_content
                input_transcription = getattr(sc, "input_transcription", None) if sc is not None else None
                if input_transcription is not None and getattr(input_transcription, "text", None) and not in_buf:
                    if getattr(live, "_interrupted", False):
                        live._interrupted = False
                    main.JarvisLive._live_turn_tracker(live).register(session, None)
                response_turn_token, response_task_id = main.JarvisLive._live_turn_tracker(live).current(session)

                sru = getattr(response, "session_resumption_update", None)
                if sru is not None and getattr(sru, "resumable", False) and getattr(sru, "new_handle", None):
                    if live._resume_handle is None:
                        main._live_log("[JARVIS] 🔗 Session resumption armed")
                    live._resume_handle = sru.new_handle

                ambient_handled = _record_input_transcription(live, sc, in_buf, ambient_handled, response_task_id)
                audio_bytes = live_audio_data(response)
                if sc and getattr(sc, "interrupted", False):
                    _drain_audio_queue(live)
                    out_buf.clear()
                    output_started = False
                    if not audio_bytes:
                        live.set_speaking(False)
                        if getattr(live, "_turn_done_event", None) is not None:
                            live._turn_done_event.clear()
                output_started = await _enqueue_model_audio(
                    live, audio_bytes, output_started, response_task_id,
                )

                if sc:
                    if getattr(sc, "interrupted", False):
                        out_buf.clear()
                    elif sc.output_transcription and sc.output_transcription.text:
                        touch = getattr(live, "_touch_active_queue_command", None)
                        if callable(touch):
                            touch()
                        main._append_transcript(out_buf, main._clean_transcript(sc.output_transcription.text))
                    if sc.turn_complete:
                        output_started = False
                        if live._wake_word_gate is not None:
                            live._wake_word_gate.rearm()
                        if live._turn_done_event:
                            live._turn_done_event.set()
                        if live._interrupted:
                            live._interrupted = False
                            in_buf.clear()
                            out_buf.clear()
                            main.JarvisLive._live_turn_tracker(live).finish(response_turn_token)
                            continue
                        ambient_handled, ok = await _handle_turn_complete(
                            live, session, in_buf, out_buf, ambient_handled, response_task_id,
                        )
                        if not ok:
                            return

                if response.tool_call and live._brain_router.backend != "local":
                    touch = getattr(live, "_touch_active_queue_command", None)
                    if callable(touch):
                        touch()
                    fn_responses = []
                    for fc in response.tool_call.function_calls:
                        main._live_log(f"[JARVIS] 📞 {fc.name}")
                        live._tools_used.add(fc.name)
                        fr = (
                            await live._execute_voice_tool_or_error(fc, task_id=response_task_id)
                            if response_task_id is not None
                            else await live._execute_voice_tool_or_error(fc)
                        )
                        if callable(touch):
                            touch()
                        fn_responses.append(fr)
                    if not await main.JarvisLive._send_live(
                        live, "send_tool_response", session=session, function_responses=fn_responses,
                    ):
                        return
                if (
                    sc
                    and sc.turn_complete
                    and not getattr(getattr(response, "tool_call", None), "function_calls", None)
                ):
                    main.JarvisLive._live_turn_tracker(live).finish(response_turn_token)
    except ConnectionClosed as exc:
        main._live_log(f"[LIVE] Ricezione interrotta: {exc}", logging.WARNING)
        main.JarvisLive._live_connection_closed(live, session)
    except BaseExceptionGroup as exc:
        if exc.subgroup((asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
            raise
        logging.getLogger("main").exception("[LIVE] TaskGroup error")
        main.JarvisLive._live_connection_closed(live, session)
    except Exception as exc:
        main._live_log(f"[JARVIS] ❌ Recv: {exc}", logging.ERROR)
        traceback.print_exc()
        live.ui.write_log(
            f"ERR: Voice receive failed — {type(exc).__name__}: {str(exc)[:160]}. Reconnecting."
        )
        raise
    finally:
        if session is getattr(live, "session", None):
            live._set_task_idle(True)


async def play_audio(live):
    main = _main()
    np = main._lazy("np")
    sd = main._lazy("sd")
    main._live_log("[JARVIS] 🔊 Play started")
    spk_name = main.get_output_device()

    def _report_audio_error(exc):
        message = (
            "Impossibile riprodurre l'audio. Verifica le impostazioni "
            f"di output di Windows ({exc})"
        )
        main._live_log(f"[JARVIS] ❌ {message}", logging.ERROR)
        live.ui.write_log(f"ERR: Audio output unavailable: {message}")

    try:
        spk_dev = await asyncio.to_thread(
            main.audio_devices.select_output, spk_name, sample_rate=main.RECEIVE_SAMPLE_RATE,
        )
    except (RuntimeError, sd.PortAudioError) as exc:
        _report_audio_error(exc)
        raise

    def _open_spk(dev):
        st = sd.RawOutputStream(
            samplerate=main.RECEIVE_SAMPLE_RATE,
            channels=main.CHANNELS,
            dtype="int16",
            blocksize=0,
            latency="high",
            device=dev,
            extra_settings=main.audio_devices.output_extra_settings(dev),
        )
        try:
            st.start()
        except Exception:
            st.close()
            raise
        return st

    def _close_spk(st):
        for operation in ("stop", "close"):
            try:
                getattr(st, operation)()
            except sd.PortAudioError as exc:
                main._live_log(f"[JARVIS] ⚠️ Audio stream {operation} failed: {exc}", logging.WARNING)

    try:
        stream = _open_spk(spk_dev)
    except Exception as err:
        main._live_log(f"[JARVIS] ⚠️ Output device '{spk_name}' failed: {err}", logging.WARNING)
        try:
            if spk_dev is None:
                raise err
            fallback = await asyncio.to_thread(
                main.audio_devices.select_output,
                "",
                sample_rate=main.RECEIVE_SAMPLE_RATE,
                exclude=(spk_dev,),
            )
            stream = _open_spk(fallback)
            spk_dev = fallback
            live.ui.write_log("SYS: Speaker unavailable — using system default output.")
        except (RuntimeError, sd.PortAudioError) as exc:
            _report_audio_error(exc)
            raise

    speaking_active = False
    last_write_end = 0.0
    carry_byte = b""
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(live.audio_in_queue.get(), timeout=0.1)
            except TimeoutError:
                carry_byte = b""
                if (
                    live._turn_done_event
                    and live._turn_done_event.is_set()
                    and live.audio_in_queue.empty()
                ):
                    barge_evt = getattr(live, "_barge_in_active", None)
                    interrupted_now = bool(getattr(live, "_interrupted", False)) or bool(
                        barge_evt is not None and barge_evt.is_set()
                    )
                    remaining = (
                        _ECHO_TAIL_SECONDS - (time.monotonic() - last_write_end)
                        if (last_write_end > 0.0 and not interrupted_now)
                        else 0.0
                    )
                    if remaining > 0.005:
                        speaking_active = False
                        continue
                    if live._echo_guard is not None:
                        live._echo_guard.reset()
                    live.set_speaking(False)
                    live._turn_done_event.clear()
                    last_write_end = 0.0
                speaking_active = False
                continue

            ambient = getattr(live, "_ambient", None)
            if ambient is not None and ambient.is_silent():
                carry_byte = b""
                continue
            if getattr(live, "_interrupted", False):
                _drain_audio_queue(live)
                carry_byte = b""
                speaking_active = False
                continue

            was_silent = not speaking_active
            batch = bytearray(carry_byte)
            batch.extend(chunk)
            carry_byte = b""

            # Adaptive pre-buffer on speech onset absorbs Gemini / WASAPI jitter
            if was_silent:
                speaking_active = True
                turn_done = bool(live._turn_done_event and live._turn_done_event.is_set())
                if not turn_done:
                    for _ in range(4):
                        if (
                            len(batch) >= _PREBUFFER_TARGET_BYTES
                            or getattr(live, "_interrupted", False)
                            or (live._turn_done_event and live._turn_done_event.is_set())
                        ):
                            break
                        try:
                            nxt = await asyncio.wait_for(live.audio_in_queue.get(), timeout=0.03)
                            batch.extend(nxt)
                        except TimeoutError:
                            break
            while len(batch) < _MAX_BATCH_BYTES:
                try:
                    batch.extend(live.audio_in_queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            if getattr(live, "_interrupted", False):
                _drain_audio_queue(live)
                carry_byte = b""
                speaking_active = False
                continue
            if len(batch) % 2:
                carry_byte = bytes((batch.pop(),))
            if not batch:
                continue
            if stream is None:
                continue

            pcm_bytes = _apply_edge_ramp(bytes(batch), fade_in=was_silent)

            if not live._page_reader_audio_active.is_set():
                level = main._pcm_level(np.frombuffer(pcm_bytes, dtype=np.int16))
                live.set_speaking(True, level=level)
                with suppress(Exception):
                    live.ui.set_audio_level(level)

            if live._page_reader_audio_active.is_set():
                continue
            try:
                if live._echo_guard is not None:
                    output_pcm = np.frombuffer(pcm_bytes, dtype=np.int16)
                    live._echo_guard.note_output(
                        output_pcm, main.RECEIVE_SAMPLE_RATE, main._pcm_level(output_pcm),
                    )
                await asyncio.to_thread(stream.write, pcm_bytes)
                last_write_end = time.monotonic()
            except sd.PortAudioError as exc:
                failed_device = spk_dev
                _close_spk(stream)
                stream = None
                if failed_device is not None:
                    try:
                        fallback = await asyncio.to_thread(
                            main.audio_devices.select_output,
                            "",
                            sample_rate=main.RECEIVE_SAMPLE_RATE,
                            exclude=(failed_device,),
                        )
                        stream = _open_spk(fallback)
                        await asyncio.to_thread(stream.write, pcm_bytes)
                        last_write_end = time.monotonic()
                    except (RuntimeError, sd.PortAudioError) as fallback_exc:
                        if stream is not None:
                            _close_spk(stream)
                            stream = None
                        _report_audio_error(fallback_exc)
                        live.set_speaking(False)
                    else:
                        spk_dev = fallback
                        live.ui.write_log(
                            "SYS: Selected speaker failed; switched to the "
                            "system default output."
                        )
                else:
                    _report_audio_error(exc)
                    live.set_speaking(False)
            except (RuntimeError, asyncio.CancelledError):
                break
    except Exception as exc:
        main._live_log(f"[JARVIS] ❌ Play: {exc}", logging.ERROR)
        raise
    finally:
        live.set_speaking(False)
        if stream is not None:
            _close_spk(stream)
