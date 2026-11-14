"""Reversible pause for Jarvis proactive notifications and voice."""
from __future__ import annotations

import threading
from typing import Any


class FocusModeController:
    def __init__(self, proactive_engine: Any) -> None:
        self._engine = proactive_engine
        self._lock = threading.RLock()
        self._active = False
        self._previous_pause_deadline: float | None = None

    def activate(self, *, consent: bool) -> dict[str, bool]:
        if consent is not True:
            raise PermissionError("Il consenso esplicito è richiesto per Focus Mode.")
        with self._lock:
            if self._active:
                return {"ok": True, "active": True, "already_active": True}
            self._previous_pause_deadline = self._engine.pause_deadline()
            self._engine.pause()
            self._active = True
            return {"ok": True, "active": True, "already_active": False}

    def deactivate(self) -> dict[str, bool]:
        with self._lock:
            if not self._active:
                return {"ok": True, "active": False, "already_inactive": True}
            deadline = self._previous_pause_deadline
            if deadline is None:
                raise RuntimeError("Lo stato precedente di Focus Mode non è disponibile.")
            self._engine.restore_pause_deadline(deadline)
            self._previous_pause_deadline = None
            self._active = False
            return {"ok": True, "active": False, "already_inactive": False}

    def is_active(self) -> bool:
        with self._lock:
            return self._active
