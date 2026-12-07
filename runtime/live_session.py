"""Gemini Live session lifecycle, keepalive, model resolution, and background task tracking."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import time
import traceback
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from runtime import get_main_module as _main

DEFAULT_LIVE_MODEL = "models/gemini-2.5-flash-native-audio-preview-12-2025"


def resolve_live_model(config_path: Path | None = None) -> str:
    """Resolve Gemini Live model from JARVIS_LIVE_MODEL, config, or safe default."""
    env_model = os.environ.get("JARVIS_LIVE_MODEL", "").strip()
    if env_model:
        return env_model
    if config_path is not None and config_path.is_file():
        with suppress(OSError, json.JSONDecodeError, TypeError):
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg_model = data.get("live_model")
                if isinstance(cfg_model, str) and cfg_model.strip():
                    return cfg_model.strip()
    return DEFAULT_LIVE_MODEL


def spawn_background_task(live, coro, *, name: str | None = None) -> asyncio.Task:
    """Create and retain a reference to a background asyncio.Task (RUF006-clean)."""
    tasks = getattr(live, "_background_tasks", None)
    if tasks is None:
        tasks = set()
        live._background_tasks = tasks
    task = asyncio.create_task(coro, name=name) if name else asyncio.create_task(coro)
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task


async def keepalive_loop(live) -> None:
    main = _main()
    if getattr(live, "_engine_caps", None) is not None:
        return
    session = live.session
    if session is None:
        return
    if not hasattr(live, "_last_audio_sent"):
        live._last_audio_sent = time.monotonic()
    while session is getattr(live, "session", None) and not getattr(live, "_session_closed", False):
        elapsed = time.monotonic() - live._last_audio_sent
        await asyncio.sleep(max(0.0, main._LIVE_KEEPALIVE_SECONDS - elapsed))
        async with main.JarvisLive._audio_send_lock(live):
            if session is not live.session or getattr(live, "_session_closed", False):
                return
            if time.monotonic() - live._last_audio_sent < main._LIVE_KEEPALIVE_SECONDS:
                continue
            msg = {"data": b"\x00" * 320, "mime_type": "audio/pcm;rate=16000"}
            if not await main.JarvisLive._send_live(live, "send_realtime_input", session=session, audio=msg):
                return
            main._live_log("[LIVE] Keep-alive inviato")


@asynccontextmanager
async def open_session(live, live_model: str, config):
    main = _main()
    if live._engine_caps is None:
        genai = main._lazy("genai")
        client = genai.Client(
            api_key=main._get_api_key(),
            http_options={"api_version": "v1alpha" if live._enhanced_live else "v1beta"},
        )
        async with client.aio.live.connect(model=live_model, config=config) as session:
            yield session
        return

    from memory.config_manager import get_pipeline, get_provider_config
    from providers import registry
    from providers.engine_pipeline import PipelineEngine

    pipe = get_pipeline()

    def part(slot):
        pid = str(pipe.get(slot) or "").strip()
        if not pid:
            return None
        cfg = dict(get_provider_config(pid))
        cfg["log"] = live.ui.write_log
        return registry.build(pid, cfg)

    engine = PipelineEngine(
        part("llm"), part("stt"), part("tts"), config=config, log=live.ui.write_log,
    )
    engine.auto_turn = not getattr(live, "_ptt_enabled", False)
    router = getattr(live, "_neural_router", None)
    if router is not None:
        engine.tool_gate = lambda text: bool(
            router.route(text, top_k=1, threshold=0.2, explore=False)
        )
    live._engine = engine
    try:
        await engine.warmup()
        yield engine
    finally:
        live._engine = None
        await engine.close()


async def _start_session_services(live) -> None:
    main = _main()
    live._loop = asyncio.get_running_loop()
    live._session_ready_event = asyncio.Event()
    live._live_send_lock = asyncio.Lock()
    live._proactive.start()
    await live._task_orchestrator.start()
    live._task_events_task = spawn_background_task(
        live, live._relay_task_events(), name="jarvis-task-hud-relay",
    )
    live._sync_hud_plugins()
    from ui_components.hud_host import use_html_hud

    if use_html_hud():
        try:
            live._hud.start(window="none")
            live.ui.show_hud_browser(live._hud.url)
            live.ui.write_log(f"SYS: HUD available at {live._hud.url}")
        except OSError as exc:
            live._hud.stop()
            live.ui.write_log(f"SYS: HUD could not start: {exc}")
    else:
        live.ui.write_log(
            "SYS: Native PyQt6 HUD active (set JARVIS_HTML_HUD=1 for embedded HTML HUD)."
        )

    live._main_task = asyncio.current_task()
    live._reconnect_event = asyncio.Event()
    if main.accessibility_hotkeys_enabled():
        try:
            live.start_accessibility_hotkeys()
            live.ui.write_log(
                "SYS: Accessibility hotkeys enabled "
                "(Ctrl+Alt+R reads the screen; Ctrl+Alt+S reports status)."
            )
        except Exception as exc:
            message = (
                f"SYS: Accessibility hotkeys requested via "
                f"{main.ACCESSIBILITY_HOTKEYS_ENV} but could not be started: {exc}"
            )
            print(f"[Accessibility] {message}")
            live.ui.write_log(message)

    def _on_confirm_result(title: str, outcome_text: str, ok: bool) -> None:
        text_msg = str(outcome_text or "").strip() or str(title or "").strip()
        hud = getattr(live, "_hud", None)
        push_chat = getattr(hud, "push_chat", None)
        write_log = getattr(live.ui, "write_log", None)
        if ok:
            asst = getattr(live, "_asst_name", "Jarvis")
            if callable(push_chat):
                push_chat("assistant", text_msg)
            if callable(write_log):
                write_log(f"{asst}: {text_msg}")
        else:
            err_msg = (
                text_msg
                if not title or title in text_msg
                else f"{title}: {text_msg}"
            )
            if callable(push_chat):
                push_chat("system", err_msg)
            if callable(write_log):
                write_log(f"ERR: {err_msg}")

    main.confirm_gate.bind(
        show=live.ui.show_confirm,
        hide=live.ui.hide_confirm,
        log=live.ui.write_log,
        keyed=getattr(live.ui, "process_voice_keyed_confirmation", False) is True,
        on_result=_on_confirm_result,
    )
    main.set_trim_notifier(live.ui.write_log)
    from core.scheduler import get_scheduler

    try:
        get_scheduler().start(live._deliver_scheduled_task)
    except (OSError, ValueError, RuntimeError) as exc:
        logging.getLogger("main").exception("Scheduler startup failed")
        live.ui.write_log(f"ERR: Scheduler non disponibile: {exc}")

    main.audio_devices.configure(main.SEND_SAMPLE_RATE, main.RECEIVE_SAMPLE_RATE)
    main.audio_devices.prefetch()

    from kernel.metrics import get_kernel_metrics

    km = get_kernel_metrics()
    try:
        from dashboard.server import DashboardServer

        live._dashboard = DashboardServer()
        live._dashboard.set_capability_registry(live._action_registry)
        live._dashboard.set_connect_callback(live._on_phone_connected)
        spawn_background_task(live, live._dashboard.serve(), name="jarvis-dashboard-serve")
        spawn_background_task(live, live._process_dashboard_commands(), name="jarvis-dashboard-cmds")
        km.mark_phase_ready("dashboard")
        km.mark_ready_if_complete()
    except Exception as exc:
        print(f"[Dashboard] Disabled: {exc}")
        live._dashboard = None
        km.mark_phase_failed("dashboard", str(exc))
        km.mark_ready_if_complete()

    try:
        from core.jarvis_runtime import get_runtime
        from core.n8n_outbox import OutboxPoller

        def _on_n8n_event(text: str) -> None:
            live.ui.write_log(f"SYS: n8n — {text}")
            with suppress(Exception):
                live._hud.say(text, speak=False)

        live._n8n_outbox = OutboxPoller(
            _on_n8n_event, get_runtime().secrets, audit=get_runtime().audit,
        )
        if live._n8n_outbox.start():
            live.ui.write_log("SYS: n8n outbox polling attivo.")
    except Exception as exc:
        print(f"[n8n outbox] Disabled: {exc}")
        live._n8n_outbox = None


def _iter_leaf_exceptions(err: BaseException) -> list[BaseException]:
    """Flatten nested BaseExceptionGroup instances into concrete leaf exceptions."""
    if isinstance(err, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for sub in err.exceptions:
            leaves.extend(_iter_leaf_exceptions(sub))
        return leaves
    return [err]


def quota_backoff_delay(attempt: int, rng=random.random) -> float:
    """Exponential backoff for 429s (1s, 2s, 4s, ... capped) with up to 25% jitter."""
    base = min(2 ** max(0, attempt), 30)
    return round(base * (1 + 0.25 * rng()), 2)


def _is_quota_error(err_str: str) -> bool:
    return bool(re.search(r"\b429\b|RESOURCE_EXHAUSTED", err_str))


async def _handle_connection_error(live, err: BaseException, resumed_with: bool) -> bool:
    """Handle connection exception; returns True to reconnect immediately without delay."""
    main = _main()
    if main._is_reconnect_signal(err):
        main._live_log("[JARVIS] Voluntary reconnect requested.")
        if not main._keep_context_of(err):
            live._resume_handle = None
        live._conn_backoff = 0
        return True

    leaves = _iter_leaf_exceptions(err) or [err]
    err_str = "\n".join(f"{type(e).__name__}: {e}" for e in leaves)
    if live._thinking_enabled and "thinking" in err_str.casefold() and (
        "invalid_argument" in err_str.casefold()
        or "400" in err_str
        or "unknown name" in err_str.casefold()
        or "unexpected keyword" in err_str.casefold()
    ):
        live._thinking_enabled = False
        live.ui.write_log(
            "SYS: Native thinking config unavailable — reconnecting with provider defaults."
        )
        return True

    if resumed_with and (
        "resum" in err_str.lower()
        or "handle" in err_str.lower()
        or "INVALID_ARGUMENT" in err_str
        or "NOT_FOUND" in err_str
    ):
        main._live_log(
            "[JARVIS] 🔗 Resumption handle rejected — starting a fresh session",
            logging.WARNING,
        )
        live.ui.write_log("SYS: Could not restore the conversation — starting fresh.")
        live._resume_handle = None
        live._conn_backoff = 0
        return True

    main._live_log(f"[JARVIS] Error ({type(err).__name__}): {err_str}", logging.ERROR)
    traceback.print_exc()

    if live._enhanced_live and (
        "INVALID_ARGUMENT" in err_str
        or "affective" in err_str.lower()
        or "proactiv" in err_str.lower()
        or "Unknown name" in err_str
        or "unexpected keyword" in err_str
    ):
        live._enhanced_live = False
        live.ui.write_log("SYS: Advanced audio features unavailable — reconnecting without them.")
        return True

    if "API key not valid" in err_str or "1007" in err_str:
        live.ui.write_log("ERR: API key invalid — please re-enter your key.")
        live.ui.set_state("SLEEPING")
        live.ui.prompt_reconfig()
        while not live.ui._win._ready:
            await asyncio.sleep(1)
        main._live_log("[JARVIS] New API key saved — reconnecting...")
        return True

    if _is_quota_error(err_str):
        attempt = getattr(live, "_quota_attempts", 0)
        live._quota_attempts = attempt + 1
        delay = quota_backoff_delay(attempt)
        live._conn_backoff = delay
        main._live_log(f"[QUOTA] 429 hit, backing off {delay:g}s", logging.WARNING)
        live.ui.write_log(f"NET: Quota Gemini raggiunta — nuovo tentativo tra {delay:g}s.")
        return False

    is_net_err = any(
        isinstance(leaf, (TimeoutError, ConnectionRefusedError, OSError))
        for leaf in leaves
    ) or any(
        k in err_str
        for k in (
            "TimeoutError",
            "timed out",
            "getaddrinfo",
            "CancelledError",
            "ConnectionRefusedError",
            "OSError",
            "Cannot connect",
        )
    )
    if is_net_err:
        backoff = min(getattr(live, "_conn_backoff", 3) * 2, 60)
        live._conn_backoff = backoff
        live.ui.write_log(
            f"NET: Connessione non riuscita — nuovo tentativo tra {backoff}s."
        )
    else:
        live._conn_backoff = 3
    return False


async def _shutdown_session_services(live) -> None:
    from core.scheduler import get_scheduler

    live._proactive.stop()
    live._set_task_idle(False)
    try:
        get_scheduler().stop()
    except (OSError, ValueError, RuntimeError) as exc:
        logging.getLogger("main").exception("Scheduler shutdown failed")
        live.ui.write_log(f"ERR: Arresto scheduler non riuscito: {exc}")

    dashboard = getattr(live, "_dashboard", None)
    if dashboard is not None and hasattr(dashboard, "stop"):
        with suppress(Exception):
            dashboard.stop()

    outbox = getattr(live, "_n8n_outbox", None)
    if outbox is not None and hasattr(outbox, "stop"):
        with suppress(Exception):
            outbox.stop()

    for coro, label in (
        (live._task_orchestrator.shutdown(), "Task orchestrator shutdown failed"),
        (live._worker_llm.close(), "Task worker LLM shutdown failed"),
    ):
        try:
            await coro
        except Exception as exc:
            logging.getLogger("main").exception(label)
            live.ui.write_log(f"ERR: {label}: {type(exc).__name__}.")
    if live._task_events_task is not None:
        relay_results = await asyncio.gather(live._task_events_task, return_exceptions=True)
        for relay_result in relay_results:
            if isinstance(relay_result, Exception):
                logging.getLogger("main").error(
                    "Task HUD relay failed during shutdown: %s",
                    relay_result,
                    exc_info=(
                        type(relay_result),
                        relay_result,
                        relay_result.__traceback__,
                    ),
                )
    current = asyncio.current_task()
    bg_tasks = [
        task for task in list(getattr(live, "_background_tasks", ()) or ())
        if task is not current and not task.done()
    ]
    for task in bg_tasks:
        task.cancel()
    if bg_tasks:
        await asyncio.gather(*bg_tasks, return_exceptions=True)
    live._hud.stop()
    browser_automation = getattr(live, "_browser_automation", None)
    if browser_automation is not None:
        try:
            browser_automation.close()
        except Exception as exc:
            message = f"SYS: Browser automation could not be closed cleanly ({type(exc).__name__})."
            print(f"[Browser] {message}")
            live.ui.write_log(message)
    try:
        live.stop_accessibility_hotkeys()
    except RuntimeError as exc:
        message = f"SYS: Accessibility hotkeys could not be fully removed: {exc}"
        print(f"[Accessibility] {message}")
        live.ui.write_log(message)
    try:
        from core.computer_use import stop_emergency_stop

        stop_emergency_stop()
    except RuntimeError as exc:
        message = f"SYS: Emergency input hotkey could not be fully removed: {exc}"
        print(f"[Computer Use] {message}")
        live.ui.write_log(message)
    if not live._plugins_stopped_evt.is_set():
        live._plugins_stopped_evt.set()
        with suppress(Exception):
            live._plugin_registry.stop_all(timeout=5.0)
    with suppress(Exception):
        from kernel.metrics import get_kernel_metrics

        get_kernel_metrics().cancel_watchdog()
    neural_router = getattr(live, "_neural_router", None)
    if neural_router is not None and hasattr(neural_router, "save"):
        try:
            neural_router.save()
        except Exception:
            logging.getLogger("main").exception("Neural router state save failed")
    hierarchical_memory = getattr(live, "_hierarchical_memory", None)
    if hierarchical_memory is not None and hasattr(hierarchical_memory, "close"):
        try:
            hierarchical_memory.close()
        except Exception:
            logging.getLogger("main").exception("Hierarchical memory close failed")
    neural_scheduler = getattr(live, "_neural_scheduler", None)
    if neural_scheduler is not None and hasattr(neural_scheduler, "shutdown"):
        try:
            await neural_scheduler.shutdown()
        except Exception:
            logging.getLogger("main").exception("Neural scheduler shutdown failed")


async def run_session_loop(live) -> None:
    main = _main()
    await _start_session_services(live)

    live_model = os.environ.get("JARVIS_LIVE_MODEL", "").strip() or getattr(
        main, "LIVE_MODEL", resolve_live_model(main.API_CONFIG_PATH)
    )
    try:
        while not live._shutdown_event.is_set():
            resumed_with = live._resume_handle is not None
            try:
                main._live_log("[JARVIS] Connecting...")
                live.ui.set_state("THINKING")
                live._engine_caps = live._resolve_engine_caps()
                config = live._build_config()
                async with (
                    live._open_session(live_model, config) as session,
                    asyncio.TaskGroup() as tg,
                ):
                    live.session = session
                    live._last_live_send = time.monotonic()
                    live._last_audio_sent = live._last_live_send
                    live._session_closed = False
                    live._live_audio_lock = asyncio.Lock()
                    live._session_ready_event.set()
                    live._set_task_idle(True)
                    live.audio_in_queue = asyncio.Queue()
                    live.out_queue = asyncio.Queue(maxsize=200)
                    live._turn_done_event = asyncio.Event()
                    live._live_personality = None
                    if live._engine_caps is None:
                        from core.live_personality import LivePersonality

                        async def send_personality(**payload):
                            return await main.JarvisLive._send_live(
                                live, "send_client_content", session=session, **payload,
                            )

                        live._live_personality = LivePersonality(
                            live._context_engine,
                            session,
                            live._initial_live_personality,
                            report=live.ui.write_log,
                            send=send_personality,
                        )
                        tg.create_task(live._live_personality.run())

                    live._pending_vision = None
                    live._vision_cam_active = False
                    live._vision_close_pending = False
                    live._vision_busy = False
                    live._vision_last_time = 0.0
                    live._interrupted = False

                    main._live_log("[JARVIS] Connected.")
                    live._quota_attempts = 0
                    if resumed_with:
                        live.ui.write_log("SYS: Reconnected — conversation restored.")
                    live.ui.set_state("LISTENING")
                    live.ui.write_log("SYS: JARVIS online.")
                    if live._dashboard:
                        await live._dashboard.broadcast({"type": "status", "state": "active"})

                    live._reconnect_event.clear()
                    tg.create_task(live._watch_reconnect())
                    tg.create_task(live._send_realtime())
                    tg.create_task(live._keepalive_loop())
                    tg.create_task(live._listen_audio())
                    tg.create_task(live._receive_audio())
                    tg.create_task(live._play_audio())
                    tg.create_task(live._run_system_monitor())
                    tg.create_task(live._run_background_monitor())
                    if live._dashboard:
                        tg.create_task(live._relay_phone_audio())
            except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
                raise
            except BaseException as err:
                if await _handle_connection_error(live, err, resumed_with):
                    continue
            finally:
                live._session_ready_event.clear()
                live._session_closed = True
                live._set_task_idle(True)
                live.session = None
                live._live_personality = None
                if len(live._session_log) >= 3:
                    spawn_background_task(
                        live, live._save_session_summary(), name="jarvis-save-summary",
                    )

            live.set_speaking(False)
            live.ui.set_state("SLEEPING")
            if live._dashboard:
                await live._dashboard.broadcast({"type": "status", "state": "sleeping"})
            delay = getattr(live, "_conn_backoff", 3)
            main._live_log(f"[JARVIS] Reconnecting in {delay}s...")
            await asyncio.sleep(delay)
    except KeyboardInterrupt:
        pass
    finally:
        await _shutdown_session_services(live)
