"""
Local wake-word detection using a configured openWakeWord model.

Design goals:
  • ZERO cost when the feature is off — openwakeword is imported ONLY inside
    start()/install helpers, never at module load. If the user never enables
    wake word, none of this touches the app.
  • ZERO latency on the audio path — the microphone callback only ever does a
    cheap, non-blocking queue push (feed()); the actual model inference runs in
    this module's own background thread, so the real-time audio thread and the
    Gemini stream are never slowed.
  • Fully local & offline — audio fed here never leaves the machine; there is no
    network call except the one-time model download the user triggers from the UI.

openwakeword ships small ONNX models (a few MB each) and runs comfortably on a
CPU. The default model is "hey_jarvis"; a locally installed model can be
selected with JARVIS_WAKE_WORD_MODEL and labeled with JARVIS_WAKE_WORD_PHRASE.
"""
from __future__ import annotations

import contextlib
import os
import queue
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

# Override with a locally installed openWakeWord model for the chosen wake phrase.
WAKE_MODEL = os.environ.get("JARVIS_WAKE_WORD_MODEL", "hey_jarvis").strip() or "hey_jarvis"
IRIS_WAKE_MODEL = os.environ.get("JARVIS_IRIS_WAKE_WORD_MODEL", "").strip()
WAKE_PHRASE = os.environ.get(
    "JARVIS_WAKE_WORD_PHRASE",
    " ".join(part.capitalize() for part in WAKE_MODEL.split("_")),
).strip()
# Score in [0,1]; above this counts as a detection. Tunable per environment.
DEFAULT_THRESHOLD = 0.5
# Mic frames arrive at 16 kHz int16; this is just the detector's input rate.
SAMPLE_RATE = 16000
MAX_BUFFERED_FRAMES = 20


class WakeWordAudioGate:
    """Keep microphone frames local until an explicit wake-word detection."""

    def __init__(
        self,
        detector: WakeWordDetector | None,
        *,
        enabled: bool = True,
        max_buffered_frames: int = MAX_BUFFERED_FRAMES,
    ) -> None:
        if max_buffered_frames < 1:
            raise ValueError("max_buffered_frames must be positive")
        self._detector = detector
        self._enabled = enabled
        self._armed = enabled
        self._lock = threading.Lock()
        self._max_buffered_frames = max_buffered_frames
        self._pending: deque[bytes] = deque(maxlen=max_buffered_frames)

    def process_frame(self, frame) -> tuple[bytes, ...]:
        """Return only frames allowed to leave the device for Gemini."""
        payload = frame.tobytes()
        if not self._enabled:
            return (payload,)

        with self._lock:
            if self._armed:
                self._pending.append(payload)
                if self._detector is not None:
                    self._detector.feed(frame)
                return ()
            frames = (*self._pending, payload)[-self._max_buffered_frames :]
            self._pending.clear()
            return frames

    def activate(self) -> None:
        """Open the gate after a detector reports a wake phrase."""
        if not self._enabled:
            return
        with self._lock:
            self._armed = False

    def rearm(self) -> None:
        """Close the gate and discard any frames left from the prior turn."""
        with self._lock:
            self._armed = self._enabled
            self._pending.clear()

    @property
    def is_armed(self) -> bool:
        with self._lock:
            return self._armed


def is_installed() -> bool:
    """True if the openwakeword package is importable (no model check)."""
    try:
        import importlib.util
        return importlib.util.find_spec("openwakeword") is not None
    except Exception:
        return False


def is_ready() -> bool:
    """True if openwakeword is installed AND its model files are present on disk.

    This is a cheap, DETERMINISTIC file-existence check. It deliberately does NOT
    construct a Model to probe readiness — doing that is slow and, worse, can clash
    with the detector's own Model when it's already running, which intermittently
    returned False and made the UI flicker to 'not downloaded'. Never raises.
    """
    if not is_installed():
        return False
    try:
        import openwakeword
        models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if not models_dir.is_dir():
            return False
        model_path = Path(WAKE_MODEL)
        has_wake = (model_path.is_file()
                    or any(models_dir.glob(f"{model_path.stem}*.onnx"))
                    or any(models_dir.glob(f"{model_path.stem}*.tflite")))
        has_mel = (any(models_dir.glob("melspectrogram*.onnx"))
                   or any(models_dir.glob("melspectrogram*.tflite")))
        has_emb = (any(models_dir.glob("embedding_model*.onnx"))
                   or any(models_dir.glob("embedding_model*.tflite")))
        return bool(has_wake and has_mel and has_emb)
    except Exception:
        return False


def install_and_download(logger: Callable[[str], None] = print,
                         notify: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """
    One-click setup for the UI button: pip-install openwakeword if missing, then
    download the wake model. Returns (ok, message). Never raises — every failure
    is reported through the returned message and the logger.
    """
    _tell = notify or (lambda _msg: None)
    try:
        if not is_installed():
            logger("Wake word: installing openwakeword (one-time)…")
            _tell("Wake word: installing openwakeword (one-time)…")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "openwakeword"],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                return False, f"pip install failed: {tail[0][:160]}"
        # Download the pretrained melspectrogram/embedding + wake models.
        logger("Wake word: downloading models…")
        _tell("Wake word: downloading models…")
        try:
            import openwakeword.utils as _u
            try:
                _u.download_models([WAKE_MODEL])
            except TypeError:
                _u.download_models()   # older signature downloads the default set
        except Exception as e:
            return False, f"model download failed: {e}"

        if not is_ready():
            return False, "installed, but the wake model could not be loaded."
        logger("Wake word: ready.")
        return True, "Wake word installed and ready."
    except Exception as e:
        return False, f"setup error: {e}"


class WakeWordDetector:
    """
    Runs the wake model in a dedicated thread. The mic thread calls feed() with
    raw int16 frames; detections invoke on_detect() (called from this thread —
    the callback must marshal to whatever loop/UI it needs).
    """

    def __init__(self, on_detect: Callable[[str], None],
                 threshold: float = DEFAULT_THRESHOLD,
                 logger: Callable[[str], None] = print,
                 notify: Callable[[str], None] | None = None):
        self._on_detect = on_detect
        self._threshold = threshold
        self._logger    = logger
        # See PluginRegistry: `logger` is the console and gets everything,
        # `notify` is the activity log and gets only what the user must act on.
        self._notify    = notify or (lambda _msg: None)
        self._queue: queue.Queue = queue.Queue(maxsize=50)
        self._thread: threading.Thread | None = None
        self._running = False
        self._model = None
        self._ready = False
        self._feed_errors = 0
        self._dropped_frames = 0
        self._models = {WAKE_MODEL: "jarvis"}
        if IRIS_WAKE_MODEL:
            if Path(IRIS_WAKE_MODEL).stem.casefold() == Path(WAKE_MODEL).stem.casefold():
                self._notify("Wake word Iris non disponibile: i modelli Jarvis e Iris devono essere distinti.")
            else:
                self._models[IRIS_WAKE_MODEL] = "iris"

    def start(self) -> bool:
        """Load the model and spawn the inference thread. Returns True on success.
        Safe to call again — a no-op if already running. Never raises."""
        if self._running:
            return True
        try:
            from openwakeword.model import Model
            self._model = Model(wakeword_models=list(self._models), inference_framework="onnx")
        except Exception as e:
            self._logger(f"Wake word: could not load model — {e}")
            if len(self._models) > 1:
                self._notify(f"Wake word Iris non disponibile: impossibile caricare il modello ({e}).")
                self._models = {WAKE_MODEL: "jarvis"}
                try:
                    self._model = Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
                except Exception as primary_error:
                    self._logger(f"Wake word: could not load Jarvis model — {primary_error}")
                    self._notify("Wake word unavailable — use the WAKE NOW button.")
                    self._model = None
                    return False
            else:
                self._notify("Wake word unavailable — use the WAKE NOW button.")
                self._model = None
                return False
        self._running = True
        self._ready = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        self._logger(f"Wake word: listening for '{WAKE_PHRASE}'.")
        return True

    def stop(self) -> None:
        self._running = False
        # unblock the thread if it's waiting on the queue
        with contextlib.suppress(queue.Full):
            self._queue.put_nowait(None)
        self._model = None
        self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def feed(self, frame_int16) -> None:
        """Called from the mic callback (real-time thread). Must stay cheap and
        never block — the frame is copied and dropped if the queue is backed up."""
        if not self._running:
            return
        try:
            # frame_int16 is a numpy int16 array (possibly 2-D mono) — flatten to 1-D
            data = frame_int16[:, 0].copy() if getattr(frame_int16, "ndim", 1) > 1 else frame_int16.copy()
            self._queue.put_nowait(data)
        except queue.Full:
            self._dropped_frames += 1
        except Exception:
            self._feed_errors += 1

    def _loop(self) -> None:
        import numpy as np
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running:
                    break
                scores = self._model.predict(np.asarray(frame, dtype=np.int16))
                detected = None
                score = self._threshold
                if isinstance(scores, dict):
                    for k, v in scores.items():
                        for model, identity in self._models.items():
                            if Path(model).stem.casefold() in k.casefold() and float(v) >= score:
                                score = float(v)
                                detected = identity
                if detected:
                    # drain any backlog so we don't double-fire on the same utterance
                    self._drain()
                    try:
                        self._on_detect(detected)
                    except Exception as e:
                        self._logger(f"Wake word: on_detect error — {e}")
            except Exception as e:
                self._logger(f"Wake word: inference error — {e}")

    def _drain(self) -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                self._queue.get_nowait()
