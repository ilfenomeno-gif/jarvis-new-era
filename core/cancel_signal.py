from __future__ import annotations

import threading


class CommandCancelled(RuntimeError):
    """Raised when a cooperative command cancellation is observed."""


class CancelSignal(threading.Event):
    def __init__(self) -> None:
        super().__init__()
        self.reason = ""

    def cancel(self, reason: str = "cancelled") -> None:
        if not self.is_set():
            self.reason = reason
            self.set()

    def raise_if_cancelled(self) -> None:
        if self.is_set():
            raise CommandCancelled(self.reason or "cancelled")
