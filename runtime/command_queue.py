"""FIFO command queue worker and watchdog orchestration."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback
import uuid

from core.cancel_signal import CancelSignal
from core.gev_commands import classify_gev_command

_SPEECH_WAIT_SECONDS = 120.0


class QueueCommandState:
    def __init__(
        self,
        name: str,
        timeout: float,
        watchdog_timeout: float,
        *,
        task_id: str,
    ) -> None:
        self._lock = threading.Lock()
        self.task_id = task_id
        self.name = name
        self.timeout = timeout
        self.watchdog_timeout = watchdog_timeout
        self.started_at = time.monotonic()
        self.cancel_signal = CancelSignal()

    def set_tool(self, name: str, timeout: float, watchdog_timeout: float) -> None:
        with self._lock:
            self.name = name
            self.timeout = timeout
            self.watchdog_timeout = watchdog_timeout
            self.started_at = time.monotonic()

    def touch(self) -> None:
        """Heartbeat: the command is still making progress (e.g. audio is playing)."""
        with self._lock:
            self.started_at = time.monotonic()

    def snapshot(self) -> tuple[str, float, float, float, float]:
        with self._lock:
            return (
                self.name,
                self.timeout,
                self.watchdog_timeout,
                self.started_at,
                self.started_at + self.timeout,
            )


def _capture_worker_stacks() -> list[tuple[str, int | None, str]]:
    stacks: list[tuple[str, int | None, str]] = []
    frames = sys._current_frames()
    for thread in threading.enumerate():
        if thread.name not in {
            "jarvis-command-fifo",
            "jarvis-command-item",
            "jarvis-screen-analysis",
        }:
            continue
        frame = frames.get(thread.ident)
        if frame is not None:
            stacks.append((thread.name, thread.ident, "".join(traceback.format_stack(frame))))
    return stacks


def _make_watchdog(
    live,
    watch_lock: threading.Lock,
    watch_finished: threading.Event,
    watch_generation: list[int],
    abort: threading.Event,
    command_state: list[QueueCommandState | None],
    task_id: str,
    timer_holder: list[threading.Timer | None],
):
    def watchdog(generation: int, scheduled_timeout: float) -> None:
        with watch_lock:
            if watch_finished.is_set() or generation != watch_generation[0]:
                return
            if not getattr(live, "_is_processing", False):
                live._queue_log(
                    "Watchdog: worker idle",
                    f"task_id={task_id}, da {scheduled_timeout:g}s (nessuna azione)",
                )
                return
            state = command_state[0]
            if state is None:
                return
            name, timeout, watchdog_timeout, started = state.snapshot()[:4]
            elapsed = time.monotonic() - started
            if elapsed < watchdog_timeout:
                watch_generation[0] += 1
                next_timer = threading.Timer(
                    watchdog_timeout - elapsed,
                    watchdog,
                    args=(watch_generation[0], watchdog_timeout),
                )
                next_timer.daemon = True
                timer_holder[0] = next_timer
                next_timer.start()
                return
            if name == "default" and getattr(live, "_is_speaking", False):
                state.set_tool("default", _SPEECH_WAIT_SECONDS, _SPEECH_WAIT_SECONDS)
                watch_generation[0] += 1
                next_timer = threading.Timer(
                    _SPEECH_WAIT_SECONDS,
                    watchdog,
                    args=(watch_generation[0], _SPEECH_WAIT_SECONDS),
                )
                next_timer.daemon = True
                timer_holder[0] = next_timer
                next_timer.start()
                return
            abort.set()
            state.cancel_signal.cancel("watchdog timeout")
            stacks = _capture_worker_stacks()
        live._cancel_screen_analysis()
        live._set_task_idle(True)
        live._queue_log(
            f"Comando {name}:",
            f"task_id={state.task_id}, timeout={timeout:g}s, elapsed={elapsed:g}s",
        )
        live._queue_log("Timeout scattato", "watchdog")
        logger = logging.getLogger("main")
        logger.warning(
            "[QUEUE] Watchdog: comando %s appeso da %gs, rilascio la coda",
            name,
            elapsed,
        )
        for thread_name, ident, stack in stacks:
            logger.warning("[QUEUE] Traceback thread %s id=%s:\n%s", thread_name, ident, stack)
        live.ui.write_log("ERR: Watchdog: comando bloccato, riprendo la coda.")
        live._hud.push_chat("system", "Watchdog: comando bloccato, riprendo la coda.")

    return watchdog


def _wait_worker_completion(
    command_thread: threading.Thread,
    state: QueueCommandState,
    abort: threading.Event,
) -> None:
    while command_thread.is_alive() and not abort.is_set():
        remaining = state.snapshot()[4] - time.monotonic()
        if remaining <= 0:
            break
        command_thread.join(timeout=min(remaining, 0.05))


def _execute_queue_item(live, text: str, from_hud: bool) -> None:
    task_id = uuid.uuid4().hex
    command_timeout = live._command_timeout_for(text)
    abort = live._command_abort_event = threading.Event()
    watch_lock = threading.Lock()
    watch_finished = threading.Event()
    watch_generation = [0]
    command_state: list[QueueCommandState | None] = [None]
    timer_holder: list[threading.Timer | None] = [None]
    watchdog = _make_watchdog(
        live,
        watch_lock,
        watch_finished,
        watch_generation,
        abort,
        command_state,
        task_id,
        timer_holder,
    )

    initial_watchdog_timeout = live._command_watchdog_timeout(text, command_timeout)
    timer = threading.Timer(
        initial_watchdog_timeout,
        watchdog,
        args=(watch_generation[0], initial_watchdog_timeout),
    )
    timer.daemon = True
    timer_holder[0] = timer
    worker_active = getattr(live, "_command_worker_active", None)
    if worker_active is not None:
        worker_active.set()
    try:
        live._queue_log("Inizio", f"task_id={task_id}")
        timer.start()
        became_idle = live._wait_for_command_idle(command_timeout, abort)
        if abort.is_set():
            return
        if not became_idle:
            logging.getLogger("main").warning(
                "Previous request still busy after %gs; releasing the queue",
                command_timeout,
            )
            live._cancel_screen_analysis()
            live._set_task_idle(True)

        with watch_lock:
            if abort.is_set():
                return
            watch_generation[0] += 1
            if timer_holder[0] is not None:
                timer_holder[0].cancel()
            watchdog_timeout = live._command_watchdog_timeout(text, command_timeout)
            initial_command_name = (
                "screen_analysis"
                if classify_gev_command(text) == "screen_analysis"
                else "default"
            )
            state = QueueCommandState(
                initial_command_name,
                command_timeout,
                watchdog_timeout,
                task_id=task_id,
            )
            command_state[0] = state
            live._active_queue_command = state
            live._is_processing = True
            live._queue_log("Task avviato", f"task_id={state.task_id}")
            active_timer = threading.Timer(
                watchdog_timeout,
                watchdog,
                args=(watch_generation[0], watchdog_timeout),
            )
            active_timer.daemon = True
            timer_holder[0] = active_timer
            active_timer.start()

        command_errors: list[BaseException] = []

        def process_command(
            command_text: str = text,
            command_from_hud: bool = from_hud,
            errors: list[BaseException] = command_errors,
            active_state: QueueCommandState = state,
        ) -> None:
            task_context = getattr(live, "_queue_task_context", None)
            if task_context is None:
                task_context = live._queue_task_context = threading.local()
            task_context.task_id = active_state.task_id
            try:
                try:
                    live._process_text_command(command_text, from_hud=command_from_hud)
                except asyncio.CancelledError as err:
                    logging.getLogger("main").warning("[QUEUE] Task cancellato, rilascio la coda")
                    errors.append(err)
                except (Exception, BaseExceptionGroup) as err:
                    errors.append(err)
            finally:
                del task_context.task_id

        command_thread = threading.Thread(
            target=process_command,
            daemon=True,
            name="jarvis-command-item",
        )
        live._queue_log("Esecuzione azione")
        command_thread.start()
        _wait_worker_completion(command_thread, state, abort)
        if abort.is_set():
            return
        if command_thread.is_alive():
            snapshot = state.snapshot()
            name, timeout = snapshot[:2]
            started = snapshot[3]
            live._release_command_after_timeout(
                timeout,
                command_name=name,
                elapsed_seconds=time.monotonic() - started,
                cancel_signal=state.cancel_signal,
                task_id=state.task_id,
            )
            return
        if command_errors:
            err = command_errors[0]
            logging.getLogger("main").exception(
                "Queued command failed",
                exc_info=(type(err), err, err.__traceback__),
            )
            message = f"Comando non riuscito: {type(err).__name__}: {err}"
            live.ui.write_log(f"ERR: {message}")
            live._hud.push_chat("system", message)
            live._set_task_idle(True)
            return
        if state.snapshot()[0] == "default" and getattr(live, "_is_speaking", False):
            # Only the spoken reply is left: long answers must not trip the 20s watchdog.
            state.set_tool("default", _SPEECH_WAIT_SECONDS, _SPEECH_WAIT_SECONDS)
        if not live._wait_for_active_command_idle(state, abort):
            if abort.is_set():
                return
            snapshot = state.snapshot()
            name, timeout = snapshot[:2]
            started = snapshot[3]
            if name == "default":
                logging.getLogger("main").warning(
                    "Command finished but the queue stayed busy for %gs; releasing silently",
                    timeout,
                )
                live._cancel_screen_analysis()
                live._set_task_idle(True)
            else:
                live._release_command_after_timeout(
                    timeout,
                    command_name=name,
                    elapsed_seconds=time.monotonic() - started,
                    cancel_signal=state.cancel_signal,
                    task_id=state.task_id,
                )
    except asyncio.CancelledError:
        logging.getLogger("main").warning("[QUEUE] Task cancellato, rilascio la coda")
        raise
    except (Exception, BaseExceptionGroup) as exc:
        logging.getLogger("main").exception("Queued command failed")
        message = f"Comando non riuscito: {type(exc).__name__}: {exc}"
        live.ui.write_log(f"ERR: {message}")
        live._hud.push_chat("system", message)
        live._set_task_idle(True)
    finally:
        with watch_lock:
            live._is_processing = False
            watch_finished.set()
            if timer_holder[0] is not None:
                timer_holder[0].cancel()
        if getattr(live, "_active_queue_command", None) is command_state[0]:
            live._active_queue_command = None
        try:
            live._set_task_idle(True)
        except Exception:
            logging.getLogger("main").exception("[QUEUE] Errore nel rilascio della coda")
        if worker_active is not None:
            worker_active.clear()
        live._command_fifo.task_done()
        live._queue_log("Rilascio lock")


def run_command_queue(live) -> None:
    """Drain live._command_fifo sequentially with per-command watchdog recovery."""
    while True:
        item = live._command_fifo.get()
        if item is None:
            live._command_fifo.task_done()
            return
        text, from_hud = item
        _execute_queue_item(live, text, from_hud)
