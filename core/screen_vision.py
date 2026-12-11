"""Proactive Vision: opt-in, local-only screen scanning that warns the user about visible errors.

Frames are captured in memory, read with local OCR and thrown away: no image and no raw OCR text is stored or sent
anywhere. Only a short, redacted excerpt of a detected error reaches the proactive channel. Frames that look like
payment, login or secret-entry screens are skipped before any text is inspected. The scan stops by itself after
``max_minutes`` and when the global emergency stop is triggered.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from core.proactive_engine import ProactiveEvent

MIN_INTERVAL = 5.0
MAX_MINUTES_LIMIT = 240.0
DEFAULT_MAX_MINUTES = 30.0
EXCERPT_CHARS = 110
MAX_FRAME_WIDTH = 2560
OCR_MAX_WORDS = 1500
OCR_TIMEOUT = 20

_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("python_traceback", re.compile(r"Traceback \(most recent call last\)|\b\w+(?:Error|Exception):\s*\S+")),
    ("crash_dialog", re.compile(
        r"has stopped working|is not responding|non risponde|ha smesso di funzionare|unhandled exception|"
        r"fatal error|application error|errore irreversibile|segmentation fault|your pc ran into a problem", re.I)),
    ("build_failure", re.compile(
        r"build failed|compilation failed|npm ERR!|error (?:CS|TS)\d{3,4}|\d+ tests? failed|test session failed", re.I)),
    ("network_error", re.compile(
        r"\b(?:404 not found|500 internal server error|502 bad gateway|503 service unavailable)\b|"
        r"ERR_(?:CONNECTION|NAME_NOT_RESOLVED|INTERNET_DISCONNECTED)\w*|nessuna connessione a internet", re.I)),
    ("system_error", re.compile(
        r"access is denied|accesso negato|disk (?:is )?full|spazio su disco insufficiente|out of memory|"
        r"memoria insufficiente|permission denied", re.I)),
)
_SENSITIVE = re.compile(
    r"\b(?:password|passphrase|passcode|otp|2fa|one[- ]time code|seed phrase|private key|chiave privata|"
    r"sign in|log ?in|accedi|credit card|card number|cvv|cvc|iban|checkout|payment|pagamento|"
    r"carta di credito|numero carta)\b", re.I)
_TOKEN_LIKE = re.compile(r"\b[A-Za-z0-9_\-]{24,}\b")
_PATH_USER = re.compile(r"(?i)\b([A-Z]:\\Users\\)[^\\\s]+")
_WHITESPACE = re.compile(r"\s+")

_LABELS = {
    "python_traceback": "un errore Python",
    "crash_dialog": "una finestra di errore o un programma bloccato",
    "build_failure": "un errore di build o di test",
    "network_error": "un errore di rete o di pagina",
    "system_error": "un errore di sistema",
}


@dataclass(frozen=True)
class Finding:
    category: str
    excerpt: str

    @property
    def key(self) -> str:
        # Letters only, first 24: OCR noise (stray symbols, digits, a mangled tail) must not make one error look new.
        normal = re.sub(r"[^a-z]", "", self.excerpt.casefold())[:24]
        return f"screen_error:{self.category}:{hashlib.sha1(normal.encode('utf-8')).hexdigest()[:12]}"

    @property
    def detail(self) -> str:
        return f"Sullo schermo vedo {_LABELS[self.category]}: «{self.excerpt}»."


def _redact(line: str) -> str:
    line = _PATH_USER.sub(r"\1…", line)
    line = _TOKEN_LIKE.sub("…", line)
    line = _WHITESPACE.sub(" ", line).strip()
    return line if len(line) <= EXCERPT_CHARS else line[: EXCERPT_CHARS - 1] + "…"


def is_sensitive(text: str) -> bool:
    return bool(_SENSITIVE.search(text))


def classify_screen_text(text: str) -> Finding | None:
    """The first visible error in ``text``, or None. Sensitive screens always yield None."""
    if not text or is_sensitive(text):
        return None
    # Jarvis' own alert (HUD, chat) can be on screen; never read it back as a new error.
    text = "\n".join(line for line in text.split("\n") if "sullo schermo vedo" not in line.casefold())
    if not text:
        return None
    for category, pattern in _ERROR_PATTERNS:
        match = pattern.search(text)
        if match:
            start = text.rfind("\n", 0, match.start()) + 1
            end = text.find("\n", match.end())
            line = text[start: end if end != -1 else len(text)]
            return Finding(category, _redact(line if line.strip() else match.group(0)))
    return None


def _ocr_text(words: Any) -> str:
    """OCR words back into lines, so a finding quotes one line, not the whole screen.

    ``computer_use.ocr_screen`` reports x/y/width/height; ``left``/``top`` are accepted too. Words are grouped by
    the vertical centre of their box, then ordered left to right.
    """
    if not isinstance(words, list):
        raise RuntimeError("OCR returned an unexpected result")
    boxes: list[tuple[float, float, str]] = []
    for word in words:
        if not isinstance(word, dict) or not isinstance(word.get("text"), str) or not word["text"].strip():
            continue
        try:
            x = float(word.get("x", word.get("left", 0)) or 0)
            y = float(word.get("y", word.get("top", 0)) or 0)
            height = float(word.get("height", 12) or 12)
        except (TypeError, ValueError):
            continue
        boxes.append((y + height / 2, x, word["text"].strip(), height))
    if not boxes:
        return ""
    heights = sorted(b[3] for b in boxes)
    tolerance = max(6.0, 0.6 * heights[len(heights) // 2])
    rows: list[list[tuple[float, float, str, float]]] = []
    for box in sorted(boxes):
        if rows and abs(box[0] - sum(b[0] for b in rows[-1]) / len(rows[-1])) <= tolerance:
            rows[-1].append(box)
        else:
            rows.append([box])
    return "\n".join(" ".join(b[2] for b in sorted(row, key=lambda b: b[1])) for row in rows)


def _fit_frame(image):
    """Shrink very wide frames (4K) so OCR stays fast and light; anything that is not an image passes through."""
    try:
        width, height = image.size
        if width <= MAX_FRAME_WIDTH:
            return image
        from PIL import Image
        return image.resize((MAX_FRAME_WIDTH, max(1, round(height * MAX_FRAME_WIDTH / width))),
                            Image.Resampling.BILINEAR)
    except Exception:
        return image


def _default_capture():
    from core import computer_use
    return computer_use.capture_screen()


def _default_ocr(image=None, monitor=None):
    from core import computer_use
    return computer_use.ocr_screen(image=image, monitor=monitor, max_words=OCR_MAX_WORDS, timeout=OCR_TIMEOUT)


class ScreenVision:
    def __init__(
        self,
        dispatch: Callable[[ProactiveEvent], bool],
        *,
        interval: float = 10.0,
        cooldown: float = 600.0,
        max_per_hour: int = 6,
        max_minutes: float = DEFAULT_MAX_MINUTES,
        capture: Callable[[], tuple[Any, Any]] | None = None,
        ocr: Callable[..., Any] | None = None,
        stop_check: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        on_stop: Callable[[str], None] | None = None,
    ) -> None:
        if interval < MIN_INTERVAL:
            raise ValueError(f"interval must be at least {MIN_INTERVAL:g} seconds")
        if not 0 < max_minutes <= MAX_MINUTES_LIMIT:
            raise ValueError(f"max_minutes must be between 0 and {MAX_MINUTES_LIMIT:g}")
        self._dispatch = dispatch
        self.interval = float(interval)
        self.cooldown = float(cooldown)
        self.max_per_hour = int(max_per_hour)
        self.max_minutes = float(max_minutes)
        self._capture = capture or _default_capture
        self._ocr = ocr or _default_ocr
        self._stop_check = stop_check or _emergency_stop
        self._clock = clock
        self._on_stop = on_stop
        self._lock = threading.RLock()
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._deadline = 0.0
        self._last_frame = ""
        self._reported: dict[str, float] = {}
        self._sent_times: list[float] = []
        self.scans = 0
        self.reported = 0
        self.stop_reason = ""

    # ---------------------------------------------------------------- one pass (also used directly by tests)
    def scan_once(self) -> ProactiveEvent | None:
        image, monitor = self._capture()
        digest = _frame_digest(image)
        with self._lock:
            self.scans += 1
            if digest and digest == self._last_frame:
                return None
            self._last_frame = digest
        findings = classify_screen_text(_ocr_text(self._ocr(image=_fit_frame(image), monitor=monitor)))
        del image
        if findings is None:
            return None
        now = self._clock()
        with self._lock:
            if now - self._reported.get(findings.key, -1e12) < self.cooldown:
                return None
            self._sent_times = [t for t in self._sent_times if now - t < 3600]
            if len(self._sent_times) >= self.max_per_hour:
                return None
        event = ProactiveEvent("screen_error", findings.key, findings.detail, confidence=0.9)
        if not self._dispatch(event):
            return None
        with self._lock:
            self._reported[findings.key] = now
            self._sent_times.append(now)
            self.reported += 1
            if len(self._reported) > 128:
                self._reported = {findings.key: now}
        return event

    # ---------------------------------------------------------------- lifecycle
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> bool:
        with self._lock:
            if self.running:
                return False
            self._halt.clear()
            self.stop_reason = ""
            self._deadline = self._clock() + self.max_minutes * 60
            self._thread = threading.Thread(target=self._run, daemon=True, name="screen-vision")
            self._thread.start()
        return True

    def stop(self, reason: str = "stopped by the user") -> None:
        with self._lock:
            self.stop_reason = self.stop_reason or reason
        self._halt.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)

    def _run(self) -> None:
        reason = "stopped"
        next_scan = 0.0
        try:
            while not self._halt.is_set():
                if self._stop_check():
                    reason = "emergency stop"
                    break
                now = self._clock()
                if now >= self._deadline:
                    reason = "time limit reached"
                    break
                if now >= next_scan:
                    next_scan = now + self.interval
                    try:
                        self.scan_once()
                    except Exception as exc:  # a capture/OCR hiccup must not end the watch
                        with self._lock:
                            self.last_error = f"{type(exc).__name__}: {exc}"[:200]
                self._halt.wait(0.2)  # short slices: the emergency stop and the time limit react quickly
            else:
                reason = self.stop_reason or reason
        finally:
            with self._lock:
                self.stop_reason = self.stop_reason or reason
            if self._on_stop is not None:
                self._on_stop(self.stop_reason)

    last_error = ""

    def status(self) -> dict[str, Any]:
        with self._lock:
            remaining = max(0.0, self._deadline - self._clock()) if self.running else 0.0
            return {"running": self.running, "scans": self.scans, "reported": self.reported,
                    "interval_s": self.interval, "minutes_left": round(remaining / 60, 1),
                    "stop_reason": self.stop_reason, "last_error": self.last_error}


def _frame_digest(image) -> str:
    try:
        return hashlib.sha1(image.tobytes()).hexdigest()
    except Exception:
        return ""


def _emergency_stop() -> bool:
    try:
        from core import computer_use
        return bool(computer_use.emergency_stop_triggered())
    except Exception:
        return False


# ------------------------------------------------------------------------------------------ process-wide instance
_STATE_LOCK = threading.Lock()
_dispatcher: Callable[[ProactiveEvent], bool] | None = None
_vision: ScreenVision | None = None


def set_dispatcher(dispatch: Callable[[ProactiveEvent], bool] | None) -> None:
    """Called once by the app with the function that delivers a proactive event to the user."""
    global _dispatcher
    _dispatcher = dispatch


def ocr_available() -> tuple[bool, str]:
    try:
        import pytesseract

        from core import computer_use
        computer_use.configure_tesseract(pytesseract)
    except ImportError:
        return False, "pytesseract is not installed"
    except RuntimeError as exc:
        return False, str(exc)
    return True, ""


def start_vision(*, interval: float = 10.0, max_minutes: float = DEFAULT_MAX_MINUTES, **kwargs) -> dict[str, Any]:
    global _vision
    with _STATE_LOCK:
        if _dispatcher is None:
            return {"ok": False, "error": "the proactive channel is not ready yet"}
        if _vision is not None and _vision.running:
            return {"ok": True, "already_running": True, **_vision.status()}
        if "ocr" not in kwargs:
            ready, why = ocr_available()
            if not ready:
                return {"ok": False, "error": f"local OCR is not available: {why}"}
        try:
            _vision = ScreenVision(_dispatcher, interval=interval, max_minutes=max_minutes, **kwargs)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        _vision.start()
        return {"ok": True, **_vision.status()}


def stop_vision() -> dict[str, Any]:
    with _STATE_LOCK:
        vision = _vision
    if vision is None or not vision.running:
        return {"ok": True, "running": False, "message": "Proactive Vision was not running."}
    vision.stop()
    return {"ok": True, **vision.status()}


def vision_status() -> dict[str, Any]:
    with _STATE_LOCK:
        vision = _vision
    if vision is None:
        return {"ok": True, "running": False, "scans": 0, "reported": 0}
    return {"ok": True, **vision.status()}
