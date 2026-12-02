from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
from typing import Optional

import numpy as np
import sounddevice as sd

from core import audio_devices
from core.voice_transport import live_audio_data
from memory.config_manager import get_output_device

try:
    import cv2
    _CV2 = True
except ImportError:
    _CV2 = False

try:
    import mss
    import mss.tools
    _MSS = True
except ImportError:
    _MSS = False

try:
    import PIL.Image
    _PIL = True
except ImportError:
    _PIL = False

try:
    import pytesseract
    from pytesseract import Output as _TESSERACT_OUTPUT
    _TESSERACT_MODULE = True
except ImportError:
    _TESSERACT_MODULE = False


def _find_tesseract() -> str | None:
    if not _TESSERACT_MODULE:
        return None
    candidates = [
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    return next((path for path in candidates if path and Path(path).exists()), None)


_TESSERACT_PATH = _find_tesseract()
_TESSERACT = _TESSERACT_PATH is not None
if _TESSERACT:
    pytesseract.pytesseract.tesseract_cmd = _TESSERACT_PATH

from google import genai
from google.genai import types as gtypes

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE        = _base_dir()
_CONFIG_PATH = _BASE / "config" / "api_keys.json"


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_config_key(key: str, value) -> None:
    try:
        from core.api_keys import _API_KEYS_LOCK, _atomic_write_json

        with _API_KEYS_LOCK:
            cfg = _load_config()
            cfg[key] = value
            _atomic_write_json(_CONFIG_PATH, cfg)
    except Exception as e:
        print(f"[Vision] ⚠️  Could not save config key '{key}': {e}")


def _get_api_key() -> str:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        try:
            from core.secret_store import SecretStore

            secrets = SecretStore(_BASE / "config" / "secrets.json")
            key = secrets.get("gemini_api_key") or secrets.get("google_api_key") or ""
        except Exception as exc:
            print(f"[Vision] SecretStore lookup failed: {type(exc).__name__}")
    if not key:
        config = _load_config()
        key = config.get("gemini_api_key") or config.get("google_api_key") or ""
    if not key:
        raise RuntimeError(
            "Chiave API Gemini mancante: imposta GEMINI_API_KEY/GOOGLE_API_KEY "
            "oppure salva la chiave nel SecretStore DPAPI (config/secrets.json) "
            "o in config/api_keys.json."
        )
    return key


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()

from core.llm_engine import resolve_vision_model

_LIVE_MODEL         = "models/gemini-2.5-flash-native-audio-preview-12-2025"
GEMINI_VISION_MODEL = resolve_vision_model()
_CHANNELS           = 1
_RECEIVE_SAMPLE_RATE = 24_000
_CHUNK_SIZE         = 1_024

_IMG_MAX_W = 1280
_IMG_MAX_H = 720
_JPEG_Q    = 82

_SYSTEM_PROMPT = (
    "You are JARVIS, Tony Stark's AI assistant. "
    "You are given an image from either the user's screen or their webcam. "
    "Analyze what you see with detail and intelligence. "
    "Describe objects, text, people, components, and their context clearly. "
    "For technical questions (circuits, code, hardware) give specific, expert answers. "
    "Be concise — 2-4 sentences — unless the question demands more detail. "
    "Speak directly to the user ('I can see...', 'You have...'). "
    "Address the user as 'sir' depending on the language they used."
)

_FRAME_CACHE_TTL_SEC = 0.75
_frame_cache_lock = threading.Lock()
_frame_cache: dict[tuple[str, int, bool], dict] = {}


def clear_frame_cache() -> None:
    """Clear the short-lived screen capture frame cache."""
    with _frame_cache_lock:
        _frame_cache.clear()


def _compress(
    img_bytes: bytes,
    source_format: str = "PNG",
    *,
    max_width: int = _IMG_MAX_W,
    max_height: int = _IMG_MAX_H,
) -> tuple[bytes, str]:
    if not _PIL:
        return img_bytes, f"image/{source_format.lower()}"

    try:
        img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
        resampling = getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS
        img.thumbnail((max_width, max_height), resampling)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q, optimize=False)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        print(f"[Vision] ⚠️  Image compress failed: {e}")
        return img_bytes, f"image/{source_format.lower()}"


def _resize_vision_image(
    image_bytes: bytes,
    max_width: int = 1024,
) -> tuple[bytes, str]:
    """Return a JPEG image no wider than max_width for Gemini requests."""
    if not _PIL:
        raise RuntimeError("Pillow è necessario per ridimensionare l'immagine Vision.")
    if max_width < 1:
        raise ValueError("max_width must be positive.")
    try:
        image = PIL.Image.open(io.BytesIO(image_bytes)).convert("RGB")
        if image.width > max_width:
            height = max(1, round(image.height * max_width / image.width))
            image = image.resize(
                (max_width, height),
                PIL.Image.Resampling.LANCZOS,
            )
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=_JPEG_Q, optimize=True)
    except Exception as exc:
        raise RuntimeError(f"Impossibile preparare l'immagine per Gemini: {exc}") from exc
    return output.getvalue(), "image/jpeg"


def _capture_screen() -> tuple[bytes, str]:

    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    with mss.mss() as sct:
        monitors = sct.monitors          # [0] = all combined, [1..n] = real screens
        target   = monitors[1] if len(monitors) > 1 else monitors[0]
        shot     = sct.grab(target)
        png      = mss.tools.to_png(shot.rgb, shot.size)

    return _compress(png, "PNG")


def _capture_vision_screen(mode: str = "screen") -> tuple[bytes, str]:
    """Capture uncompressed screen pixels for the Vision resizing step."""
    if mode not in {"screen", "active_window"}:
        raise ValueError(f"Modalità di cattura non supportata: {mode!r}.")
    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    window = None
    if mode == "active_window":
        try:
            import pygetwindow
        except ImportError as exc:
            raise RuntimeError("pygetwindow è necessario per catturare la finestra attiva.") from exc
        window = pygetwindow.getActiveWindow()
        if window is None or window.isMinimized or window.width <= 0 or window.height <= 0:
            raise RuntimeError("Nessuna finestra attiva visibile da catturare.")

    with mss.mss() as sct:
        if window is None:
            target = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        else:
            desktop = sct.monitors[0]
            left = max(window.left, desktop["left"])
            top = max(window.top, desktop["top"])
            right = min(window.left + window.width, desktop["left"] + desktop["width"])
            bottom = min(window.top + window.height, desktop["top"] + desktop["height"])
            if right <= left or bottom <= top:
                raise RuntimeError("La finestra attiva è fuori dallo schermo visibile.")
            target = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        shot = sct.grab(target)
        return mss.tools.to_png(shot.rgb, shot.size), "image/png"


@dataclass(frozen=True)
class OCRText:
    """A recognized text fragment in absolute screen coordinates."""

    text: str
    confidence: float
    box: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        left, top, width, height = self.box
        return left + width // 2, top + height // 2


def _capture_screen_image():
    if not _MSS or not _PIL:
        raise RuntimeError("mss and pillow are required for local screen OCR")
    with mss.mss() as sct:
        monitors = sct.monitors
        target = monitors[1] if len(monitors) > 1 else monitors[0]
        shot = sct.grab(target)
    return PIL.Image.frombytes("RGB", shot.size, shot.rgb), target


def _get_active_window_info() -> dict | None:
    """Return active window title and bounds when available, without raising."""
    try:
        import pygetwindow

        win = pygetwindow.getActiveWindow()
        if win is None:
            return None
        return {
            "title": str(getattr(win, "title", "") or ""),
            "box": [
                int(getattr(win, "left", 0)),
                int(getattr(win, "top", 0)),
                int(getattr(win, "width", 0)),
                int(getattr(win, "height", 0)),
            ],
        }
    except Exception:
        return None


def _extract_ocr_from_image(
    image,
    monitor: dict,
    min_confidence: float = 45.0,
) -> list[OCRText]:
    if not _TESSERACT:
        return []
    data = pytesseract.image_to_data(image, output_type=_TESSERACT_OUTPUT.DICT)
    results: list[OCRText] = []
    for index, raw_text in enumerate(data.get("text", [])):
        text = raw_text.strip()
        try:
            confidence = float(data["conf"][index])
        except (KeyError, TypeError, ValueError):
            confidence = 0.0
        if not text or confidence < min_confidence:
            continue
        box = (
            int(monitor["left"]) + int(data["left"][index]),
            int(monitor["top"]) + int(data["top"][index]),
            int(data["width"][index]),
            int(data["height"][index]),
        )
        results.append(OCRText(text, confidence, box))
    return results


def _grab_screen_shot(mode: str = "screen") -> tuple[bytes, tuple[int, int], dict, dict | None]:
    """Capture screen/active window pixels via mss, returning (rgb, size, target, win_info)."""
    if mode not in {"screen", "active_window"}:
        raise ValueError(f"Modalità di cattura non supportata: {mode!r}.")
    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    active_info = _get_active_window_info()
    window = None
    if mode == "active_window":
        try:
            import pygetwindow
        except ImportError as exc:
            raise RuntimeError("pygetwindow è necessario per catturare la finestra attiva.") from exc
        window = pygetwindow.getActiveWindow()
        if window is None or window.isMinimized or window.width <= 0 or window.height <= 0:
            raise RuntimeError("Nessuna finestra attiva visibile da catturare.")

    with mss.mss() as sct:
        if window is None:
            target = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        else:
            desktop = sct.monitors[0]
            left = max(window.left, desktop["left"])
            top = max(window.top, desktop["top"])
            right = min(window.left + window.width, desktop["left"] + desktop["width"])
            bottom = min(window.top + window.height, desktop["top"] + desktop["height"])
            if right <= left or bottom <= top:
                raise RuntimeError("La finestra attiva è fuori dallo schermo visibile.")
            target = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        shot = sct.grab(target)
        return bytes(shot.rgb), (int(shot.size[0]), int(shot.size[1])), dict(target), active_info


def capture_screen_context(
    mode: str = "screen",
    *,
    include_ocr: bool = True,
    min_confidence: float = 45.0,
    max_width: int = _IMG_MAX_W,
    use_cache: bool = True,
) -> dict:
    """Capture screen/window with LANCZOS downscaling, frame cache, and structured context."""
    if isinstance(max_width, bool) or int(max_width) < 1:
        raise ValueError("max_width must be positive.")
    max_width = int(max_width)
    rgb_bytes, (orig_w, orig_h), monitor, active_info = _grab_screen_shot(mode)
    frame_hash = hashlib.sha256(rgb_bytes).hexdigest()
    cache_key = (mode, int(max_width), bool(include_ocr))
    now_mono = time.monotonic()

    if use_cache:
        with _frame_cache_lock:
            entry = _frame_cache.get(cache_key)
            if (
                entry is not None
                and entry["hash"] == frame_hash
                and (now_mono - entry["ts"]) <= _FRAME_CACHE_TTL_SEC
            ):
                return {
                    **entry["payload"],
                    "cached": True,
                    "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                }

    ocr_items: list[OCRText] = []
    if _PIL:
        pil_img = PIL.Image.frombytes("RGB", (orig_w, orig_h), rgb_bytes)
        if include_ocr and _TESSERACT:
            ocr_items = _extract_ocr_from_image(pil_img, monitor, min_confidence=min_confidence)
        max_h = max(1, round(orig_h * max_width / max(1, orig_w))) if orig_w > max_width else orig_h
        resampling = getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS
        resized = pil_img.copy()
        resized.thumbnail((max_width, max_h), resampling)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=_JPEG_Q, optimize=False)
        image_bytes, mime_type = buf.getvalue(), "image/jpeg"
    else:
        if not _MSS:
            raise RuntimeError("mss is not installed.")
        image_bytes = mss.tools.to_png(rgb_bytes, (orig_w, orig_h))
        mime_type = "image/png"

    ocr_text = " ".join(item.text for item in ocr_items)
    payload = {
        "ok": True,
        "mode": mode,
        "active_window": active_info,
        "resolution": {"width": orig_w, "height": orig_h},
        "ocr_text": ocr_text,
        "ocr_items": [
            {"text": item.text, "confidence": item.confidence, "box": list(item.box)}
            for item in ocr_items
        ],
        "image_bytes": image_bytes,
        "mime_type": mime_type,
        "cached": False,
        "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
    }
    if use_cache:
        with _frame_cache_lock:
            _frame_cache[cache_key] = {"hash": frame_hash, "ts": now_mono, "payload": payload}
    return payload


def read_screen_text(min_confidence: float = 45.0) -> list[OCRText]:
    """Return visible text and bounding boxes without sending the screen away."""
    if not _TESSERACT:
        return []
    image, monitor = _capture_screen_image()
    return _extract_ocr_from_image(image, monitor, min_confidence=min_confidence)


def find_text(target: str, min_confidence: float = 45.0) -> OCRText | None:
    """Find a visible text fragment, preferring exact and then partial matches."""
    wanted = " ".join(target.casefold().split())
    if not wanted:
        return None
    matches = read_screen_text(min_confidence)
    for item in matches:
        if " ".join(item.text.casefold().split()) == wanted:
            return item
    for item in matches:
        if wanted in " ".join(item.text.casefold().split()):
            return item
    return None


def wait_for_text(target: str, timeout: float = 8.0, poll_interval: float = 0.5) -> OCRText | None:
    """Poll OCR until text appears or the timeout expires."""
    if not _TESSERACT:
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            found = find_text(target)
        except Exception as exc:
            print(f"[Vision] OCR scan failed: {exc}")
            found = None
        if found:
            return found
        time.sleep(poll_interval)
    return None


def _cv2_backend() -> int:
    """Return the best OpenCV camera backend for the current OS."""
    if not _CV2:
        return 0
    os_name = _get_os()
    if os_name == "windows":
        return cv2.CAP_DSHOW    
    if os_name == "mac":
        return cv2.CAP_AVFOUNDATION  
    return cv2.CAP_ANY


def _probe_camera(index: int, backend: int, warmup: int = 5) -> bool:

    if not _CV2:
        return False
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return False
    for _ in range(warmup):
        cap.read()
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        return False
    return bool(np.mean(frame) > 8)


def _detect_camera_index() -> int:

    backend = _cv2_backend()
    print("[Vision] 🔍 Auto-detecting camera...")
    for idx in range(6):
        if _probe_camera(idx, backend):
            print(f"[Vision] ✅ Camera found at index {idx}")
            _save_config_key("camera_index", idx)
            return idx
        print(f"[Vision] ⚠️  Camera index {idx}: no usable frame")

    print("[Vision] ⚠️  No camera found — defaulting to index 0")
    _save_config_key("camera_index", 0)
    return 0


def _get_camera_index() -> int:
    cfg = _load_config()
    if "camera_index" in cfg:
        return int(cfg["camera_index"])
    return _detect_camera_index()


def _capture_camera() -> tuple[bytes, str]:
    if not _CV2:
        raise RuntimeError("OpenCV (cv2) is not installed. Run: pip install opencv-python")

    index   = _get_camera_index()
    backend = _cv2_backend()
    cap     = cv2.VideoCapture(index, backend)

    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"Camera index {index} could not be opened.")

    try:
        for _ in range(10):
            cap.read()
        ret, frame = cap.read()
    finally:
        cap.release()

    if not ret or frame is None:
        raise RuntimeError("Camera returned no frame.")

    if _PIL:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        resampling = getattr(PIL.Image, "Resampling", PIL.Image).LANCZOS
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), resampling)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q)
        return buf.getvalue(), "image/jpeg"

    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, _JPEG_Q])
    return buf.tobytes(), "image/jpeg"

class _VisionSession:
    def __init__(self):
        self._loop:       Optional[asyncio.AbstractEventLoop] = None
        self._thread:     Optional[threading.Thread]          = None
        self._session                                          = None
        self._out_queue:  Optional[asyncio.Queue]             = None
        self._audio_in:   Optional[asyncio.Queue]             = None
        self._ready_evt:  threading.Event                     = threading.Event()
        self._player                                           = None
        self._lock:       threading.Lock                       = threading.Lock()
        self._background_tasks: set[asyncio.Task]              = set()

    def start(self, player=None, timeout: float = 25.0) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                if player is not None:
                    self._player = player
                return
            self._player = player
            self._thread = threading.Thread(
                target=self._run_event_loop,
                daemon=True,
                name="VisionSessionThread",
            )
            self._thread.start()

        if not self._ready_evt.wait(timeout=timeout):
            raise RuntimeError(f"Vision session did not connect within {timeout}s.")
        print("[Vision] ✅ Session ready")

    def analyze(self, image_bytes: bytes, mime_type: str, user_text: str) -> None:
        if not self._loop or not self._out_queue:
            print("[Vision] ⚠️  Session not started — dropping request")
            return
        asyncio.run_coroutine_threadsafe(
            self._out_queue.put((image_bytes, mime_type, user_text)),
            self._loop,
        )

    def is_ready(self) -> bool:
        return self._session is not None

    def _run_event_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._session_loop())

    async def _session_loop(self) -> None:
        self._out_queue = asyncio.Queue(maxsize=30)
        self._audio_in  = asyncio.Queue()

        client = genai.Client(
            api_key=_get_api_key(),
            http_options={"api_version": "v1beta"},
        )
        config = gtypes.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            system_instruction=_SYSTEM_PROMPT,
            speech_config=gtypes.SpeechConfig(
                voice_config=gtypes.VoiceConfig(
                    prebuilt_voice_config=gtypes.PrebuiltVoiceConfig(
                        voice_name="Charon"
                    )
                )
            ),
        )

        backoff = 2.0
        while True:
            try:
                print("[Vision] 🔌 Connecting...")
                async with client.aio.live.connect(
                    model=_LIVE_MODEL, config=config
                ) as session:
                    self._session = session
                    self._ready_evt.set()
                    backoff = 2.0  
                    print("[Vision] ✅ Connected")

                    async with asyncio.TaskGroup() as tg:
                        tg.create_task(self._send_loop())
                        tg.create_task(self._recv_loop())
                        tg.create_task(self._play_loop())

            except* Exception as eg:
                for exc in eg.exceptions:
                    print(f"[Vision] ⚠️  Session error: {exc}")
            finally:
                self._session = None
                self._ready_evt.clear()

            print(f"[Vision] 🔄 Reconnecting in {backoff:.0f}s...")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 1.5, 30.0)
            self._ready_evt.set()  

    async def _send_loop(self) -> None:
        while True:
            image_bytes, mime_type, user_text = await self._out_queue.get()
            if not self._session:
                print("[Vision] ⚠️  No session — dropping image")
                continue
            try:
                b64 = base64.b64encode(image_bytes).decode("ascii")
                await self._session.send_client_content(
                    turns={
                        "parts": [
                            {"inline_data": {"mime_type": mime_type, "data": b64}},
                            {"text": user_text},
                        ]
                    },
                    turn_complete=True,
                )
                print(f"[Vision] 📤 Sent {len(image_bytes):,} bytes — '{user_text[:60]}'")
            except Exception as e:
                print(f"[Vision] ⚠️  Send error: {e}")
                raise  # propagate to TaskGroup → triggers session reconnect

    async def _recv_loop(self) -> None:
        transcript: list[str] = []
        try:
            async for response in self._session.receive():
                audio_data = live_audio_data(response)
                if audio_data:
                    await self._audio_in.put(audio_data)

                sc = response.server_content
                if not sc:
                    continue

                if sc.output_transcription and sc.output_transcription.text:
                    chunk = sc.output_transcription.text.strip()
                    if chunk:
                        transcript.append(chunk)

                if sc.turn_complete:
                    if transcript and self._player:
                        full = re.sub(r"\s+", " ", " ".join(transcript)).strip()
                        if full:
                            self._player.write_log(f"Jarvis: {full}")
                            print(f"[Vision] 💬 {full}")
                    transcript = []
                    # Auto-close camera ~2s after JARVIS finishes speaking
                    if self._player and hasattr(self._player, "stop_camera_stream"):
                        async def _deferred_close():
                            await asyncio.sleep(2.0)
                            try:
                                self._player.stop_camera_stream()
                            except Exception:
                                pass
                        task = asyncio.create_task(_deferred_close())
                        self._background_tasks.add(task)
                        task.add_done_callback(self._background_tasks.discard)

        except Exception as e:
            print(f"[Vision] ⚠️  Recv error: {e}")
            raise  

    async def _play_loop(self) -> None:
        try:
            device = await asyncio.to_thread(
                audio_devices.select_output, get_output_device(),
                sample_rate=_RECEIVE_SAMPLE_RATE,
            )
            stream = sd.RawOutputStream(
                samplerate=_RECEIVE_SAMPLE_RATE,
                channels=_CHANNELS,
                dtype="int16",
                blocksize=_CHUNK_SIZE,
                device=device,
                extra_settings=audio_devices.output_extra_settings(device),
            )
            try:
                stream.start()
            except Exception:
                stream.close()
                raise
        except (RuntimeError, sd.PortAudioError) as exc:
            print("[Audio] Impossibile riprodurre l'audio. Verifica le "
                  f"impostazioni di output di Windows ({exc})")
            raise
        try:
            while True:
                chunk = await self._audio_in.get()
                await asyncio.to_thread(stream.write, chunk)
        except Exception as e:
            print(f"[Vision] ❌ Play error: {e}")
            print("[Audio] Impossibile riprodurre l'audio. Verifica le "
                  "impostazioni di output di Windows")
            raise
        finally:
            stream.stop()
            stream.close()

_session      = _VisionSession()
_session_lock = threading.Lock()
_session_up   = False


def _ensure_session(player=None) -> None:
    global _session_up
    with _session_lock:
        if not _session_up:
            _session.start(player=player)
            _session_up = True
        elif player is not None:
            _session._player = player


def screen_process(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> bool:

    params    = parameters or {}
    user_text = (params.get("text") or params.get("user_text") or "").strip()
    angle     = params.get("angle", "screen").lower().strip()

    if not user_text:
        print("[Vision] ⚠️  No question provided — aborting")
        return False

    print(f"[Vision] ▶ angle={angle!r}  question='{user_text[:80]}'")

    try:
        _ensure_session(player=player)
    except Exception as e:
        print(f"[Vision] ❌ Could not start session: {e}")
        return False

    try:
        if angle == "camera":
            image_bytes, mime_type = _capture_camera()
            print(f"[Vision] 📷 Camera: {len(image_bytes):,} bytes")
            if player and hasattr(player, "start_camera_stream"):
                try:
                    player.start_camera_stream()
                except Exception as _e:
                    print(f"[Vision] ⚠️  Camera stream failed: {_e}")
            elif player and hasattr(player, "show_camera_frame"):
                try:
                    player.show_camera_frame(image_bytes)
                except Exception as _e:
                    print(f"[Vision] ⚠️  Camera preview failed: {_e}")
        else:
            image_bytes, mime_type = _capture_screen()
            print(f"[Vision] 🖥️  Screen: {len(image_bytes):,} bytes")
    except Exception as e:
        print(f"[Vision] ❌ Capture error: {e}")
        return False

    _session.analyze(image_bytes, mime_type, user_text)
    return True


def warmup_session(player=None) -> None:
    try:
        _ensure_session(player=player)
    except Exception as e:
        print(f"[Vision] ⚠️  Warmup failed: {e}")

def get_element_coordinates(element_name: str) -> tuple[int, int] | None:
    """Find an element locally first, then use Gemini spatial grounding as fallback."""
    try:
        local_match = find_text(element_name)
        if local_match:
            coords = local_match.center
            print(f"[Vision] OCR found '{element_name}' at {coords}")
            return coords
    except Exception as exc:
        print(f"[Vision] Local OCR unavailable: {exc}")

    try:
        from google import genai
        from google.genai import types
        import pyautogui
        import io
        import re

        client = genai.Client(api_key=_get_api_key())
        image_bytes, _ = _capture_screen()
        
        if _PIL:
            import PIL.Image
            img = PIL.Image.open(io.BytesIO(image_bytes))
        else:
            print("[Vision] PIL not installed for coordinate extraction.")
            return None
        
        prompt = f"Return the 2D bounding box coordinates [ymin, xmin, ymax, xmax] of the '{element_name}' element on this screen. Return ONLY the coordinates."
        
        response = client.models.generate_content(
            model=GEMINI_VISION_MODEL,
            contents=[img, prompt],
            config=types.GenerateContentConfig(
                temperature=0.0,
            )
        )
        
        text = response.text.strip()
        match = re.search(r'\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]', text)
        if match:
            ymin, xmin, ymax, xmax = map(int, match.groups())
            
            # Spatial coordinates are typically 0-1000
            screen_width, screen_height = pyautogui.size()
            center_x = (xmin + xmax) / 2 / 1000 * screen_width
            center_y = (ymin + ymax) / 2 / 1000 * screen_height
            print(f"[Vision] Found '{element_name}' at ({int(center_x)}, {int(center_y)})")
            return (int(center_x), int(center_y))
        else:
            print(f"[Vision] Could not parse coordinates for '{element_name}': {text}")
            
    except Exception as e:
        print(f"[Vision] Coordinate extraction failed: {e}")
        
    return None

if __name__ == "__main__":
    print("[TEST] screen_processor.py")
    print("=" * 52)
    mode = input("angle — screen / camera (default: screen): ").strip().lower() or "screen"
    q    = input("Question (Enter = default): ").strip() or "What do you see? Be brief."

    t0 = time.perf_counter()
    warmup_session()
    print(f"Session ready in {time.perf_counter()-t0:.2f}s\n")

    t1 = time.perf_counter()
    ok = screen_process({"angle": mode, "text": q})
    print(f"Queued in {time.perf_counter()-t1:.3f}s — waiting for audio...")
    time.sleep(10)
    print("Done." if ok else "Failed.")