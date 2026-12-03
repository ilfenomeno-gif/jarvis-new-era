"""Bounded local OCR monitoring for an explicitly selected GUI window."""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core import computer_use
from core.audit_log import AuditLog
from core.cancel_signal import CancelSignal, CommandCancelled
from core.gui_observer import GUIObserver

_BASE_DIR = Path(__file__).resolve().parents[1]
_PAYMENT_SIGNAL = re.compile(
    r"\b(payment|checkout|pay\s+now|purchase|billing|credit\s+card|card\s+number|"
    r"cvv|cvc|iban|pagamento|paga|acquista|carta\s+di\s+credito|numero\s+carta|"
    r"codice\s+cvv|codice\s+cvc)\b",
    re.IGNORECASE,
)


class ScreenWatchdog:
    def __init__(
        self,
        window_title: str,
        *,
        duration_seconds: float = 60,
        poll_interval_seconds: float = 2,
        observer: Any = None,
        capture: Callable[..., tuple[Any, dict[str, int]]] | None = None,
        ocr: Callable[..., list[dict[str, Any]]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        audit_log: AuditLog | None = None,
        watch_keywords: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not 1 <= duration_seconds <= 300
        ):
            raise ValueError("duration_seconds deve essere tra 1 e 300.")
        if (
            isinstance(poll_interval_seconds, bool)
            or not isinstance(poll_interval_seconds, (int, float))
            or not 0.5 <= poll_interval_seconds <= 10
        ):
            raise ValueError("poll_interval_seconds deve essere tra 0.5 e 10.")
        self.window_title = window_title
        self.duration_seconds = float(duration_seconds)
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.observer = observer or GUIObserver(window_title=window_title)
        self.capture = capture or self.observer.capture_validated_window
        if ocr is None:
            try:
                import pytesseract
            except ImportError as exc:
                raise RuntimeError(
                    "OCR locale richiede il pacchetto pytesseract installato."
                ) from exc
            computer_use.configure_tesseract(pytesseract)
            self.ocr = computer_use.ocr_screen
        else:
            self.ocr = ocr
        self.clock = clock
        self.sleep = sleep
        self.audit_log = audit_log or AuditLog(_BASE_DIR / "config" / "audit.jsonl")
        self.watch_keywords = tuple(
            kw.strip() for kw in (watch_keywords or ()) if isinstance(kw, str) and kw.strip()
        )

    def run(self, cancel_signal: CancelSignal | None = None) -> dict[str, Any]:
        if cancel_signal is not None and cancel_signal.is_set():
            return self._finish(
                "cancelled",
                False,
                self.window_title,
                0,
                "Monitoraggio cancellato cooperativamente.",
            )
        if computer_use.emergency_stop_triggered():
            return self._finish(
                "emergency_stop",
                False,
                self.window_title,
                0,
                "Monitoraggio interrotto dal pulsante di emergenza.",
            )
        window = self.observer.validate_active_window()
        identity = window["hwnd"], window["process"]
        title = window["window_title"]
        self._audit("started", title, "Monitoraggio OCR locale avviato.")
        deadline = self.clock() + self.duration_seconds
        observations = 0

        try:
            while self.clock() < deadline:
                self._check_stop(cancel_signal)
                if computer_use.emergency_stop_triggered():
                    return self._finish(
                        "emergency_stop",
                        False,
                        title,
                        observations,
                        "Monitoraggio interrotto dal pulsante di emergenza.",
                    )
                image, monitor = self.capture(expected_identity=identity)
                words = self.ocr(image=image, monitor=monitor)
                observations += 1
                self._check_stop(cancel_signal)
                if computer_use.emergency_stop_triggered():
                    return self._finish(
                        "emergency_stop",
                        False,
                        title,
                        observations,
                        "Monitoraggio interrotto dal pulsante di emergenza.",
                    )
                text = self._extract_ocr_text(words)
                if _PAYMENT_SIGNAL.search(text):
                    return self._finish(
                        "payment_screen_stop",
                        False,
                        title,
                        observations,
                        "Rilevata una schermata potenzialmente di pagamento.",
                    )
                matched_kw = self._match_watch_keyword(text)
                if matched_kw is not None:
                    return self._finish(
                        "keyword_matched",
                        True,
                        title,
                        observations,
                        f"Rilevata parola chiave monitorata sullo schermo: {matched_kw!r}.",
                    )
                remaining = deadline - self.clock()
                if remaining > 0:
                    self.sleep(min(self.poll_interval_seconds, remaining))
        except CommandCancelled:
            return self._finish(
                "cancelled",
                False,
                title,
                observations,
                "Monitoraggio cancellato cooperativamente.",
            )

        return self._finish(
            "duration_elapsed",
            True,
            title,
            observations,
            "Durata massima raggiunta; nessun input è stato inviato.",
        )

    def _finish(
        self,
        state: str,
        ok: bool,
        title: str,
        observations: int,
        detail: str,
    ) -> dict[str, Any]:
        self._audit(state, title, detail)
        return {
            "ok": ok,
            "state": state,
            "window_title": title,
            "observations": observations,
            "message": detail,
        }

    def _audit(self, outcome: str, title: str, detail: str) -> None:
        self.audit_log.record(
            tool="gui_screen_watchdog",
            outcome=outcome,
            arguments={"window_title": title},
            detail=f"[F4] {detail}",
        )

    def _match_watch_keyword(self, text: str) -> str | None:
        if not self.watch_keywords or not text:
            return None
        lowered = text.casefold()
        for kw in self.watch_keywords:
            if kw.casefold() in lowered:
                return kw
        return None

    @staticmethod
    def _check_stop(cancel_signal: CancelSignal | None) -> None:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()

    @staticmethod
    def _extract_ocr_text(words: Any) -> str:
        if not isinstance(words, list):
            raise RuntimeError("OCR locale non ha restituito una lista di parole.")
        text = []
        for word in words:
            if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                raise RuntimeError("OCR locale ha restituito una parola non valida.")
            if word["text"].strip():
                text.append(word["text"].strip())
        return " ".join(text)
