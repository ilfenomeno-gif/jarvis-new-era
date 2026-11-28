"""
JARVIS plugin: timer Pomodoro.

Persiste lo stato del timer su disco (``memory/pomodoro_state.json``) tramite
scrittura atomica così da funzionare in modo affidabile anche quando eseguito
nel sottoprocesso sandboxed (`sandboxed=True`, una invocazione per comando).
Quando `player` in-process è disponibile, mantiene anche gli annunci in tempo reale.
"""

from __future__ import annotations

import contextlib
import threading
import time
from pathlib import Path

from plugins._plugin_utils import MEMORY_DIR, atomic_write_json, load_json

PLUGIN = {
    "name": "pomodoro_timer",
    "description": (
        "Avvia, interrompe o mostra lo stato di un timer Pomodoro (cicli di "
        "lavoro e pausa con annuncio vocale ad ogni cambio di fase). Usare "
        "action='start' con work_minutes/break_minutes/long_break_minutes/"
        "cycles opzionali per iniziare; action='stop' per fermare il timer "
        "attivo; action='status' per sapere in che fase si trova e quanto "
        "tempo resta. NON usare 'reminder' per questo: e uno strumento "
        "diverso pensato per promemoria singoli, non per cicli ricorrenti."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "Una tra: 'start', 'stop', 'status'."},
            "work_minutes": {"type": "NUMBER", "description": "Durata della fase di lavoro in minuti. Predefinito 25."},
            "break_minutes": {"type": "NUMBER", "description": "Durata della pausa breve in minuti. Predefinito 5."},
            "long_break_minutes": {"type": "NUMBER", "description": "Durata della pausa lunga (dopo 'cycles' cicli) in minuti. Predefinito 15."},
            "cycles": {"type": "NUMBER", "description": "Numero di cicli lavoro+pausa prima della pausa lunga. Predefinito 4."},
        },
        "required": ["action"],
    },
}

_STATE_PATH = MEMORY_DIR / "pomodoro_state.json"
_lock = threading.Lock()
_DEFAULT_STATE = {
    "active": False,
    "phase": None,
    "phase_ends_at_epoch": 0.0,
    "cycles_completed": 0,
    "cycles_target": 4,
    "work_minutes": 25.0,
    "break_minutes": 5.0,
    "long_break_minutes": 15.0,
}
_bg_stop_event: threading.Event | None = None
_bg_thread: threading.Thread | None = None


def _state_file(parameters: dict | None = None) -> Path:
    if isinstance(parameters, dict) and parameters.get("_state_path"):
        return Path(str(parameters["_state_path"]))
    return _STATE_PATH


def _load_state(path: Path) -> dict:
    raw = load_json(path, {})
    state = dict(_DEFAULT_STATE)
    if isinstance(raw, dict):
        state.update(raw)
    return state


def _save_state(path: Path, state: dict) -> None:
    serializable = {k: state.get(k, v) for k, v in _DEFAULT_STATE.items()}
    atomic_write_json(path, serializable)


def _phase_minutes(state: dict, phase: str) -> float:
    if phase == "work":
        return float(state["work_minutes"])
    if phase == "break":
        return float(state["break_minutes"])
    return float(state["long_break_minutes"])


def _sync_state(state: dict, now: float | None = None) -> bool:
    """Advance elapsed phases mathematically against wall-clock epoch time."""
    if not state.get("active"):
        return False
    now = time.time() if now is None else now
    changed = False
    while state.get("active") and now >= float(state.get("phase_ends_at_epoch", 0.0)):
        prev_phase = state.get("phase")
        if prev_phase == "work":
            state["cycles_completed"] = int(state.get("cycles_completed", 0)) + 1
            target = max(1, int(state.get("cycles_target", 4)))
            next_phase = "long_break" if state["cycles_completed"] % target == 0 else "break"
        else:
            next_phase = "work"
        state["phase"] = next_phase
        duration = _phase_minutes(state, next_phase) * 60.0
        state["phase_ends_at_epoch"] = float(state.get("phase_ends_at_epoch", now)) + max(1.0, duration)
        changed = True
    return changed


def _speak(text: str) -> None:
    """Annuncio vocale locale best-effort: non deve mai far crashare il thread del timer."""
    try:
        import pyttsx3
        engine = pyttsx3.init()
        engine.say(text)
        engine.runAndWait()
        engine.stop()
    except Exception:
        pass


def _log(player, text: str) -> None:
    if player:
        with contextlib.suppress(Exception):
            player.write_log(f"JARVIS: {text}")


def _run_loop(player, stop_event: threading.Event, path: Path) -> None:
    while not stop_event.is_set():
        with _lock:
            state = _load_state(path)
            if not state.get("active"):
                break
            prev_phase = state.get("phase")
            if _sync_state(state):
                _save_state(path, state)
                next_phase = state.get("phase")
                cycles_completed = state.get("cycles_completed", 0)
            else:
                next_phase = prev_phase
                cycles_completed = 0
            remaining = max(0.1, float(state["phase_ends_at_epoch"]) - time.time())
        if next_phase != prev_phase:
            messages = {
                "work": "Pausa finita. Si torna al lavoro.",
                "break": f"Ciclo {cycles_completed} completato. Inizia una pausa breve.",
                "long_break": f"Ottimo lavoro, {cycles_completed} cicli completati. Inizia una pausa lunga.",
            }
            text = messages.get(str(next_phase), "Cambio fase Pomodoro.")
            _log(player, f"Pomodoro: {text}")
            _speak(text)
        stop_event.wait(timeout=min(1.0, remaining))


def _start(params: dict, player, path: Path) -> str:
    global _bg_stop_event, _bg_thread
    with _lock:
        state = _load_state(path)
        if state.get("active"):
            return "Sir, c'e già un timer Pomodoro attivo. Lo interrompa prima con action='stop' se vuole cambiarne i parametri."

        try:
            work = float(params.get("work_minutes") or 25)
            brk = float(params.get("break_minutes") or 5)
            long_brk = float(params.get("long_break_minutes") or 15)
            cycles = int(params.get("cycles") or 4)
        except (TypeError, ValueError):
            return "Sir, i parametri del timer devono essere numerici."
        if work <= 0 or brk <= 0 or long_brk <= 0 or cycles <= 0:
            return "Sir, i valori del timer devono essere maggiori di zero."

        new_state = {
            "active": True,
            "phase": "work",
            "phase_ends_at_epoch": time.time() + work * 60.0,
            "cycles_completed": 0,
            "cycles_target": cycles,
            "work_minutes": work,
            "break_minutes": brk,
            "long_break_minutes": long_brk,
        }
        _save_state(path, new_state)

        if player is not None:
            stop_event = threading.Event()
            _bg_stop_event = stop_event
            _bg_thread = threading.Thread(
                target=_run_loop, args=(player, stop_event, path), daemon=True,
            )
            _bg_thread.start()

    return (
        f"Timer Pomodoro avviato: {work:g} minuti di lavoro, {brk:g} di pausa breve, "
        f"pausa lunga di {long_brk:g} minuti ogni {cycles} cicli."
    )


def _stop(path: Path) -> str:
    global _bg_stop_event
    with _lock:
        state = _load_state(path)
        if not state.get("active"):
            return "Sir, non c'e nessun timer Pomodoro attivo."
        _sync_state(state)
        completed = int(state.get("cycles_completed", 0))
        state["active"] = False
        _save_state(path, state)
        stop_event = _bg_stop_event
        _bg_stop_event = None
    if stop_event is not None:
        stop_event.set()
    return f"Timer Pomodoro interrotto. Cicli completati in questa sessione: {completed}."


def _status(path: Path) -> str:
    with _lock:
        state = _load_state(path)
        if not state.get("active"):
            return "Sir, non c'e nessun timer Pomodoro attivo al momento."
        now = time.time()
        if _sync_state(state, now=now):
            _save_state(path, state)
        remaining = max(0, float(state["phase_ends_at_epoch"]) - now)
        minutes, seconds = divmod(int(remaining), 60)
        phase_label = {
            "work": "lavoro",
            "break": "pausa breve",
            "long_break": "pausa lunga",
        }.get(str(state["phase"]), "lavoro")
        completed = int(state.get("cycles_completed", 0))
    return (
        f"Fase attuale: {phase_label}, restano {minutes} minuti e {seconds} secondi. "
        f"Cicli completati: {completed}."
    )


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters if isinstance(parameters, dict) else {}
    action = str(params.get("action", "")).strip().lower()
    path = _state_file(params)
    try:
        if action == "start":
            result_text = _start(params, player, path)
        elif action == "stop":
            result_text = _stop(path)
        elif action == "status":
            result_text = _status(path)
        else:
            return f"Sir, azione '{action}' non riconosciuta. Usare start, stop o status."
    except Exception as e:
        return f"Sir, il plugin pomodoro_timer ha riscontrato un errore: {e}"

    _log(player, result_text)
    return result_text
