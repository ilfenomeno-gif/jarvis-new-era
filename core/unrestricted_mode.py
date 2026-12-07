"""Opt-in Unrestricted Computer Use controller & physical Kill-Switch state."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_log = logging.getLogger("jarvis.unrestricted")

_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STATE_PATH = _ROOT / "data" / "unrestricted_state.json"
_ALLOWED_SOURCES = frozenset({"hud", "hotkey", "cli", "test"})


@dataclass(frozen=True)
class UnrestrictedState:
    enabled: bool = False
    persist: bool = False
    active_run_id: str | None = None
    active_backend: str = ""
    active_app: str = ""
    step_count: int = 0
    emergency_stopped: bool = False
    stop_reason: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _cu_emergency_stopped() -> bool:
    try:
        from core.computer_use import emergency_stop_triggered

        return bool(emergency_stop_triggered())
    except Exception:
        return False


class UnrestrictedController:
    """Thread-safe controller governing opt-in Unrestricted Computer Use and Kill-Switch."""

    def __init__(
        self,
        *,
        state_path: Path | None = None,
        load_persisted: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._state_path = Path(state_path) if state_path is not None else _DEFAULT_STATE_PATH
        self._enabled = False
        self._persist = False
        self._active_run_id: str | None = None
        self._active_backend = ""
        self._active_app = ""
        self._step_count = 0
        self._emergency_stopped = False
        self._stop_reason = ""
        self._updated_at = time.time()
        self._stop_hooks: list[Callable[[str], None]] = []
        self._status_listeners: list[Callable[[dict[str, Any]], None]] = []
        if load_persisted and (state_path is not None or not os.environ.get("PYTEST_CURRENT_TEST")):
            self._load_persisted()

    def _load_persisted(self) -> None:
        try:
            if not self._state_path.exists():
                return
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and data.get("persist") is True:
            self._persist = True
            self._enabled = bool(data.get("enabled", False))
            self._updated_at = float(data.get("updated_at") or time.time())
            if self._enabled:
                self._clear_and_arm_emergency_stop()

    def _save_persisted(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "enabled": bool(self._enabled and self._persist),
                "persist": bool(self._persist),
                "updated_at": self._updated_at,
            }
            self._state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            _log.debug("Failed to persist unrestricted state: %s", exc)

    def _snapshot_unlocked(self) -> UnrestrictedState:
        stopped = self._emergency_stopped or _cu_emergency_stopped()
        return UnrestrictedState(
            enabled=bool(self._enabled and not stopped),
            persist=self._persist,
            active_run_id=self._active_run_id,
            active_backend=self._active_backend,
            active_app=self._active_app,
            step_count=self._step_count,
            emergency_stopped=stopped,
            stop_reason=self._stop_reason,
            updated_at=self._updated_at,
        )

    def state(self) -> UnrestrictedState:
        with self._lock:
            return self._snapshot_unlocked()

    def is_unrestricted_active(self) -> bool:
        with self._lock:
            return bool(self._enabled and not self._emergency_stopped and not _cu_emergency_stopped())

    def set_unrestricted(
        self,
        enabled: bool,
        *,
        source: str = "hud",
        persist: bool | None = None,
    ) -> UnrestrictedState:
        src = str(source or "").strip().casefold()
        if src not in _ALLOWED_SOURCES:
            raise PermissionError(f"Unrestricted mode cannot be toggled from source {source!r}")

        listeners: list[Callable[[dict[str, Any]], None]] = []
        with self._lock:
            self._enabled = bool(enabled)
            if persist is not None:
                self._persist = bool(persist)
            if self._enabled:
                self._emergency_stopped = False
                self._stop_reason = ""
                self._clear_and_arm_emergency_stop()
            else:
                self._active_run_id = None
                self._active_backend = ""
                self._active_app = ""
                self._step_count = 0
            self._updated_at = time.time()
            if persist is not None or self._persist:
                self._save_persisted()
            snap = self._snapshot_unlocked()
            listeners = list(self._status_listeners)

        self._record_audit("enable" if snap.enabled else "disable", f"source={src}")
        self._emit_listeners(listeners, snap.to_dict())
        return snap

    def clear_stale_emergency_stop(self) -> None:
        """Clear a prior emergency stop latch before starting a newly approved run."""
        with self._lock:
            self._emergency_stopped = False
            self._stop_reason = ""
        try:
            from core import computer_use

            if hasattr(computer_use, "reset_emergency_stop"):
                computer_use.reset_emergency_stop()
        except Exception as exc:
            _log.debug("reset_emergency_stop failed: %s", exc)

    def _clear_and_arm_emergency_stop(self) -> None:
        try:
            from core import computer_use

            if hasattr(computer_use, "reset_emergency_stop"):
                computer_use.reset_emergency_stop()
            try:
                computer_use.arm_emergency_stop()
            except Exception as exc:
                _log.debug("Emergency hotkey arming deferred/unavailable: %s", exc)
        except Exception as exc:
            _log.debug("computer_use unavailable while arming kill-switch: %s", exc)

    def trigger_kill_switch(self, reason: str = "user_stop") -> UnrestrictedState:
        clean_reason = str(reason or "user_stop").strip()[:120] or "user_stop"
        hooks: list[Callable[[str], None]] = []
        listeners: list[Callable[[dict[str, Any]], None]] = []
        with self._lock:
            self._emergency_stopped = True
            self._stop_reason = clean_reason
            self._enabled = False
            self._updated_at = time.time()
            # Keep persisted startup preference intact on emergency STOP; only explicit
            # user toggle OFF clears persistence across restarts.
            hooks = list(self._stop_hooks)
            listeners = list(self._status_listeners)
            snap = self._snapshot_unlocked()

        try:
            from core.computer_use import trigger_emergency_stop

            trigger_emergency_stop()
        except Exception as exc:
            _log.debug("trigger_emergency_stop failed: %s", exc)

        for hook in hooks:
            try:
                hook(clean_reason)
            except Exception as exc:
                _log.warning("Kill-switch stop hook failed: %s", exc)

        self._record_audit("kill_switch", clean_reason)
        self._emit_listeners(listeners, snap.to_dict())
        return snap

    def update_live_status(
        self,
        *,
        backend: str | None = None,
        app: str | None = None,
        step: int | None = None,
        run_id: str | None = None,
        clear_run: bool = False,
    ) -> UnrestrictedState:
        listeners: list[Callable[[dict[str, Any]], None]] = []
        with self._lock:
            if clear_run:
                self._active_run_id = None
                self._active_backend = ""
                self._active_app = ""
                self._step_count = 0
            else:
                if run_id is not None:
                    self._active_run_id = run_id
                if backend is not None:
                    self._active_backend = str(backend)
                if app is not None:
                    self._active_app = str(app)
                if step is not None:
                    self._step_count = max(0, int(step))
            self._updated_at = time.time()
            snap = self._snapshot_unlocked()
            listeners = list(self._status_listeners)
        self._emit_listeners(listeners, snap.to_dict())
        return snap

    def register_stop_hook(self, hook: Callable[[str], None]) -> Callable[[], None]:
        with self._lock:
            self._stop_hooks.append(hook)

        def _unregister() -> None:
            with self._lock:
                if hook in self._stop_hooks:
                    self._stop_hooks.remove(hook)

        return _unregister

    def register_status_listener(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._status_listeners.append(listener)

        def _unregister() -> None:
            with self._lock:
                if listener in self._status_listeners:
                    self._status_listeners.remove(listener)

        return _unregister

    def _emit_listeners(
        self,
        listeners: list[Callable[[dict[str, Any]], None]],
        payload: dict[str, Any],
    ) -> None:
        for listener in listeners:
            try:
                listener(dict(payload))
            except Exception as exc:
                _log.debug("Unrestricted status listener error: %s", exc)

    def _record_audit(self, outcome: str, detail: str) -> None:
        try:
            from core.audit_log import AuditLog

            AuditLog(_ROOT / "config" / "audit.jsonl").record(
                tool="unrestricted_mode",
                outcome=outcome,
                detail=detail,
            )
        except Exception as exc:
            _log.debug("Unrestricted audit write skipped: %s", exc)


_CONTROLLER_LOCK = threading.Lock()
_CONTROLLER: UnrestrictedController | None = None


def get_unrestricted_controller() -> UnrestrictedController:
    global _CONTROLLER
    with _CONTROLLER_LOCK:
        if _CONTROLLER is None:
            _CONTROLLER = UnrestrictedController()
        return _CONTROLLER


def reset_unrestricted_controller(*, load_persisted: bool = False) -> UnrestrictedController:
    global _CONTROLLER
    with _CONTROLLER_LOCK:
        _CONTROLLER = UnrestrictedController(load_persisted=load_persisted)
        return _CONTROLLER


def is_unrestricted_active() -> bool:
    return get_unrestricted_controller().is_unrestricted_active()


def set_unrestricted(
    enabled: bool,
    *,
    source: str = "hud",
    persist: bool | None = None,
) -> UnrestrictedState:
    return get_unrestricted_controller().set_unrestricted(enabled, source=source, persist=persist)


def trigger_kill_switch(reason: str = "user_stop") -> UnrestrictedState:
    return get_unrestricted_controller().trigger_kill_switch(reason=reason)


def update_live_status(
    *,
    backend: str | None = None,
    app: str | None = None,
    step: int | None = None,
    run_id: str | None = None,
    clear_run: bool = False,
) -> UnrestrictedState:
    return get_unrestricted_controller().update_live_status(
        backend=backend,
        app=app,
        step=step,
        run_id=run_id,
        clear_run=clear_run,
    )
