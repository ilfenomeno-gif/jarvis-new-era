"""hud_bridge.py - ponte tra Jarvis e l'HUD (jarvis_hud.html).

Solo libreria standard. Opzionali: psutil (CPU/RAM/disco/rete), nvidia-smi (GPU).
L'HUD viene servito su http://127.0.0.1:8765 e riceve dati runtime via SSE.
Metriche non disponibili sono trasmesse come null e mostrate come N/D.

Uso minimo:
    hud = HudBridge()
    hud.on_message = lambda testo: ...      # chiamata quando scrivi nella chat dell'HUD
    hud.set_plugins_from_dir("plugins")
    hud.start()
    hud.say("Ciao")                         # messaggio in chat + molecole che si separano
"""
from __future__ import annotations

import contextlib
import hmac
import json
import logging
import os
import platform
import queue
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

HUD_HTML = Path(__file__).with_name("jarvis_hud.html")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_log = logging.getLogger(__name__)


def _drain_request_body(handler: BaseHTTPRequestHandler, max_drain: int = 65536) -> None:
    """Drain a bounded POST body before an early error response to avoid Windows TCP RST."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        length = 0
    if 0 < length <= max_drain:
        with contextlib.suppress(OSError, ValueError):
            handler.rfile.read(length)
    handler.close_connection = True


class HudBridge:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int | None = None,
        html_path: Path = HUD_HTML,
    ):
        if port is None:
            port = int(os.environ.get("JARVIS_HUD_PORT", "8765"))
        if not 0 <= port <= 65535:
            raise ValueError("HUD port must be between 0 and 65535.")
        self.host, self.port, self.html_path = host, port, Path(html_path)
        self.on_message: Callable[[str], None] | None = None   # testo scritto nella chat dell'HUD
        self.on_plugin: Callable[[str], None] | None = None    # click su una molecola plugin
        self.on_system: Callable[[str], None] | None = None    # azione dal tab SISTEMA dell'HUD
        self.on_iris_visibility: Callable[[bool], None] | None = None
        self.symbiosis_provider: Callable[[], dict] | None = None
        self.clipboard_history_provider: Callable[[], list[dict]] | None = None
        self.network_details_provider: Callable[[str], dict] | None = None
        self._chat_listener: Callable[[str, str], None] | None = None
        self._clients: set[queue.Queue] = set()
        self._lock = threading.Lock()
        self._stats: dict[str, float | int | str | None] = {
            "gpu": None,
            "cpu": None,
            "ram": None,
            "disk": None,
            "net": None,
            "temperature": None,
            "uptime": None,
            "processes": None,
            "os": platform.system(),
        }
        self._gpu_name = ""
        self._plugins: list[dict] = []
        self._task_snapshot: dict[str, dict] = {}
        self._runtime: dict = {
            "skills": {"active": 0, "total": 0},
            "task": {"status": "idle", "completed": 0, "total": 0, "progress": 0},
        }
        self._state = "starting"
        self._speaking = False
        self._speak_timer: threading.Timer | None = None
        self._server: ThreadingHTTPServer | None = None
        self._stop = threading.Event()
        self._cb_executor: ThreadPoolExecutor | None = ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="hud-cb",
        )
        self._gpu_ok = os.name == "nt"
        self._auth_token = secrets.token_urlsafe(32)

    # ------------------------------------------------------------------ API pubblica
    @property
    def auth_token(self) -> str:
        return self._auth_token

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def start(self, window: str = "app") -> str:
        """Avvia server e raccolta statistiche. window: 'app' | 'browser' | 'none'."""
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silenzia il log di default
                pass

            def _host_ok(self) -> bool:  # difesa da DNS rebinding
                return self.headers.get("Host", "") in (f"127.0.0.1:{bridge.port}", f"localhost:{bridge.port}")

            def _api_authorized(self) -> bool:
                if self.headers.get("X-HUD") != "1":
                    return False
                token = self.headers.get("X-HUD-Token", "")
                return bool(token) and hmac.compare_digest(token, bridge._auth_token)

            def _stream_authorized(self) -> bool:
                token = self.headers.get("X-HUD-Token", "")
                if not token:
                    query = parse_qs(urlsplit(self.path).query)
                    token = (query.get("token") or [""])[0]
                return bool(token) and hmac.compare_digest(token, bridge._auth_token)

            def do_GET(self):
                if not self._host_ok():
                    return self.send_error(403)
                request_path = urlsplit(self.path).path
                if request_path in ("/", "/index.html"):
                    html_text = bridge.html_path.read_text(encoding="utf-8")
                    injected = html_text.replace(
                        '/*__JARVIS_HUD_TOKEN__*/""',
                        json.dumps(bridge._auth_token),
                        1,
                    )
                    data = injected.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                elif request_path == "/events":
                    if not self._stream_authorized():
                        return self.send_error(403)
                    self._sse()
                elif request_path == "/api/symbiosis/clipboard":
                    if not self._api_authorized():
                        return self.send_error(403)
                    if bridge.clipboard_history_provider is None:
                        return self.send_error(503, "Monitoraggio appunti non disponibile")
                    try:
                        self._send_json({"items": bridge.clipboard_history_provider()})
                    except (OSError, ValueError):
                        logging.getLogger(__name__).exception("[SYMBIOSIS][HUD] Lettura appunti non riuscita")
                        return self.send_error(500, "Impossibile leggere gli appunti")
                elif request_path.startswith("/api/symbiosis/network/"):
                    if not self._api_authorized():
                        return self.send_error(403)
                    category = request_path.removeprefix("/api/symbiosis/network/")
                    if category not in {"wifi", "interfaces", "ports", "neighbors", "public_ip"}:
                        return self.send_error(404)
                    if bridge.network_details_provider is None:
                        return self.send_error(503, "Monitoraggio rete non disponibile")
                    try:
                        self._send_json(bridge.network_details_provider(category))
                    except (OSError, ValueError, RuntimeError) as exc:
                        logging.getLogger(__name__).warning(
                            "[SYMBIOSIS][HUD] Dettagli rete non disponibili: %s", type(exc).__name__)
                        return self.send_error(503, "Dettagli rete non disponibili")
                elif request_path in {"/api/tasks", "/api/tasks/"}:
                    if not self._api_authorized():
                        return self.send_error(403)
                    with bridge._lock:
                        tasks_payload = [
                            bridge._public_task(task)
                            for task in bridge._task_snapshot.values()
                        ]
                    self._send_json({"tasks": tasks_payload})
                elif request_path.startswith("/api/tasks/"):
                    if not self._api_authorized():
                        return self.send_error(403)
                    task_id = unquote(request_path.removeprefix("/api/tasks/"))
                    if not task_id or "/" in task_id:
                        return self.send_error(400)
                    with bridge._lock:
                        raw_task = bridge._task_snapshot.get(task_id)
                        task_detail = bridge._task_detail(raw_task) if raw_task is not None else None
                    if task_detail is None:
                        return self.send_error(404)
                    self._send_json({"task": task_detail})
                else:
                    self.send_error(404)

            def _send_json(self, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _sse(self):
                q: queue.Queue = queue.Queue(maxsize=200)
                with bridge._lock:
                    bridge._clients.add(q)
                    hello = {
                        "type": "hello",
                        "stats": dict(bridge._stats),
                        "gpu_name": bridge._gpu_name,
                        "plugins": list(bridge._plugins),
                        "speaking": bridge._speaking,
                        "runtime": dict(bridge._runtime),
                        "state": bridge._state,
                        "tasks": [
                            bridge._public_task(task)
                            for task in bridge._task_snapshot.values()
                        ],
                    }
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(f"data: {json.dumps(hello)}\n\n".encode())
                    self.wfile.flush()
                    while not bridge._stop.is_set():
                        try:
                            msg = q.get(timeout=15)
                            self.wfile.write(f"data: {msg}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError) as exc:
                    _log.debug("HUD SSE stream closed (%s)", type(exc).__name__)
                finally:
                    with bridge._lock:
                        bridge._clients.discard(q)

            def do_POST(self):
                # l'header custom + token effimero blocca richieste cross-site e client locali non autorizzati
                if not self._host_ok() or not self._api_authorized():
                    _drain_request_body(self)
                    return self.send_error(403)
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    _drain_request_body(self)
                    return self.send_error(400)
                if n < 0:
                    _drain_request_body(self)
                    return self.send_error(400)
                if n > 65536:
                    self.close_connection = True
                    return self.send_error(413)
                try:
                    raw = self.rfile.read(n) if n else b"{}"
                    body = json.loads(raw or b"{}")
                except (ValueError, json.JSONDecodeError):
                    return self.send_error(400)
                if self.path == "/api/chat" and isinstance(body.get("text"), str) and body["text"].strip():
                    bridge._fire(bridge.on_message, body["text"].strip()[:4000])
                elif self.path == "/api/plugin" and isinstance(body.get("name"), str):
                    bridge._fire(bridge.on_plugin, body["name"][:200])
                elif self.path == "/api/system" and isinstance(body.get("action"), str):
                    bridge._fire(bridge.on_system, body["action"][:200])
                elif self.path == "/api/iris" and type(body.get("visible")) is bool:
                    bridge._fire(bridge.on_iris_visibility, body["visible"])
                else:
                    return self.send_error(400)
                self.send_response(204)
                self.end_headers()

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = int(self._server.server_address[1])
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, name="hud-http", daemon=True).start()
        threading.Thread(target=self._stats_loop, name="hud-stats", daemon=True).start()
        if window != "none":
            self.open_window(window)
        return self.url

    def stop(self) -> None:
        self._stop.set()
        self._broadcast({"type": "shutdown"})
        if self._speak_timer:
            self._speak_timer.cancel()
            self._speak_timer = None
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
        executor, self._cb_executor = self._cb_executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def set_plugins(self, items: Iterable[str | dict]) -> None:
        """['gev_plugin', {'name': 'spotify', 'active': False}, ...]"""
        out = []
        for it in items:
            if isinstance(it, str):
                out.append({"name": it, "active": True})
            else:
                out.append({"name": str(it["name"]), "active": bool(it.get("active", True))})
        with self._lock:
            self._plugins = out
        self._broadcast({"type": "plugins", "items": out})

    def set_runtime(self, snapshot: dict) -> None:
        with self._lock:
            self._runtime = snapshot
        self._broadcast({"type": "runtime", "runtime": snapshot})

    def set_state(self, state: str) -> None:
        normalized = state.strip().lower()
        with self._lock:
            self._state = normalized
        self._broadcast({"type": "state", "state": normalized})

    def set_plugins_from_dir(self, folder: str | os.PathLike) -> None:
        names = sorted(p.stem for p in Path(folder).glob("*.py") if not p.name.startswith("_"))
        self.set_plugins(names)

    def push_chat(self, role: str, text: str) -> None:
        self._broadcast({"type": "chat", "role": role, "text": text})
        if self._chat_listener is not None:
            self._chat_listener(role, text)

    def push_chat_stream(self, phase: str, text: str = "") -> None:
        """Publish an incremental assistant message on the existing HUD SSE channel."""
        if phase not in {"start", "append", "end"}:
            raise ValueError("chat stream phase must be start, append, or end")
        if not isinstance(text, str):
            raise TypeError("chat stream text must be a string")
        self._broadcast({"type": "chat_stream", "phase": phase, "text": text})
        if self._chat_listener is not None:
            self._chat_listener("stream", f"{phase}\n{text}")

    def set_chat_listener(
        self, listener: Callable[[str, str], None] | None
    ) -> None:
        if listener is not None and not callable(listener):
            raise TypeError("chat listener must be callable or None")
        self._chat_listener = listener

    def set_task_snapshot(self, tasks: list[dict]) -> None:
        """Cache task details for the HUD and publish a result-free snapshot."""
        snapshot: dict[str, dict] = {}
        for task in tasks:
            if not isinstance(task, dict):
                raise TypeError("task snapshots must contain dictionaries")
            task_id = task.get("task_id")
            if not isinstance(task_id, str) or not task_id:
                raise ValueError("task snapshots require a non-empty task_id")
            snapshot[task_id] = dict(task)
        with self._lock:
            self._task_snapshot = snapshot
        self._broadcast({
            "type": "task_snapshot",
            "tasks": [self._public_task(task) for task in snapshot.values()],
        })

    def push_task_event(self, event: dict) -> None:
        """Publish a TaskManager event to HUD clients on the existing SSE stream."""
        if not isinstance(event, dict):
            raise TypeError("task event must be a dictionary")
        self._broadcast({"type": "task_event", "event": event})

    @staticmethod
    def _public_task(task: dict) -> dict:
        return {
            key: task.get(key)
            for key in (
                "task_id",
                "role",
                "status",
                "progress",
                "progress_message",
                "created_at",
                "updated_at",
            )
        }

    @staticmethod
    def _task_detail(task: dict) -> dict:
        return {
            **HudBridge._public_task(task),
            "result": task.get("result"),
            "error": task.get("error"),
        }

    def command(self, action: str, **kwargs) -> None:
        """Send a command to the HUD so Jarvis can drive the 3D map UI.

        The HUD (jarvis_hud.html) handles these in its `handleEvent` "command"
        case. Actions include map_view(), reveal(on), top_view(on),
        open_system(id), pick(id), tour(), run(scenario), say(text), and
        set_task(progress, status). Unknown actions are ignored by the HUD.
        """
        self._broadcast({"type": "command", "action": str(action), **kwargs})

    def say(self, text: str, speak: bool = True, role: str = "assistant") -> None:
        """Mostra il messaggio in chat; se speak=True le molecole si separano per una durata stimata.
        Se hai il vero inizio/fine dell'audio usa set_speaking() e passa speak=False."""
        self.push_chat(role, text)
        if speak:
            self.push_visemes(text)
            self.set_speaking(True)
            if self._speak_timer:
                self._speak_timer.cancel()
            self._speak_timer = threading.Timer(max(1.2, len(text) / 14), self.set_speaking, args=(False,))
            self._speak_timer.daemon = True
            self._speak_timer.start()

    def push_visemes(self, text: str) -> list[dict[str, object]]:
        """Derive mouth viseme frames from text and publish them to the HUD."""
        from core.viseme import text_to_visemes

        cleaned = str(text or "").strip()
        if not cleaned:
            return []
        frames = [
            {"viseme": viseme, "duration": float(duration)}
            for viseme, duration in text_to_visemes(cleaned)
        ]
        if frames:
            self._broadcast({"type": "visemes", "frames": frames})
        return frames

    def set_speaking(self, on: bool, level: float | None = None) -> None:
        """level 0..1 (opzionale): ampiezza audio reale per pilotare la separazione."""
        with self._lock:
            self._speaking = on
        self._broadcast({"type": "speak", "on": on, "level": level})

    def open_window(self, mode: str = "app") -> None:
        url = self.url
        if mode == "app" and sys.platform == "win32":
            from core.gev_chrome import open_chrome_url

            try:
                open_chrome_url(url)
                return
            except FileNotFoundError as exc:
                _log.debug("Chrome app window unavailable (%s), falling back to default browser", exc)
        webbrowser.open(url)

    # ------------------------------------------------------------------ interni
    def _fire(self, cb: Callable | None, arg: str) -> None:
        if not cb or self._stop.is_set():
            return
        executor = self._cb_executor
        if executor is None:
            executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hud-cb")
            self._cb_executor = executor
        with contextlib.suppress(RuntimeError):
            executor.submit(cb, arg)

    def _broadcast(self, payload: dict) -> None:
        msg = json.dumps(payload)
        with self._lock:
            for q in list(self._clients):
                with contextlib.suppress(queue.Full):
                    q.put_nowait(msg)

    def _read_gpu(self) -> tuple[float | None, str]:
        if not self._gpu_ok:
            return None, ""
        from core.gpu_metrics import read_nvidia_gpu_metrics

        metrics = read_nvidia_gpu_metrics()
        if metrics.utilization is None:
            return None, ""
        return metrics.utilization, metrics.name

    def _stats_loop(self) -> None:
        last_net, last_t = None, time.time()
        anchor = Path.home().anchor or "/"
        first_sample = True
        while not self._stop.is_set():
            with self._lock:
                has_clients = bool(self._clients)
            if not first_sample and not has_clients:
                self._stop.wait(1.0)
                continue
            first_sample = False
            with self._lock:
                s = dict(self._stats)
            for key in ("gpu", "cpu", "ram", "disk", "net", "temperature", "uptime", "processes"):
                s[key] = None
            if psutil is not None:
                try:
                    s["cpu"] = psutil.cpu_percent(interval=None)
                    s["ram"] = psutil.virtual_memory().percent
                    s["uptime"] = max(0.0, time.time() - psutil.boot_time())
                    s["processes"] = len(psutil.pids())
                except (OSError, psutil.Error) as exc:
                    _log.debug("HUD CPU/RAM/process metrics probe failed: %s", type(exc).__name__)
                with contextlib.suppress(OSError, psutil.Error):
                    s["disk"] = psutil.disk_usage(anchor).percent
                try:
                    io = psutil.net_io_counters()
                except (OSError, psutil.Error):
                    io = None
                if io is not None:
                    now, total = time.time(), io.bytes_sent + io.bytes_recv
                    if last_net is not None and now > last_t:
                        s["net"] = max(0.0, (total - last_net) / (now - last_t))
                    last_net, last_t = total, now
                from core.hw_metrics import read_max_temperature_celsius

                temp = read_max_temperature_celsius(psutil_mod=psutil)
                if temp is not None:
                    s["temperature"] = temp
            g, gpu_name = self._read_gpu()
            if g is not None:
                s["gpu"] = g
            else:
                gpu_name = ""
            with self._lock:
                self._gpu_name = gpu_name
                self._stats = s
            symbiosis = None
            if self.symbiosis_provider is not None:
                try:
                    symbiosis = self.symbiosis_provider()
                except Exception:
                    logging.getLogger(__name__).exception("[SYMBIOSIS][HUD] Lettura stato non riuscita")
            self._broadcast({"type": "stats", "stats": s, "gpu_name": gpu_name,
                             "symbiosis": symbiosis})
            self._stop.wait(2.0)


if __name__ == "__main__":  # prova rapida: python hud_bridge.py
    hud = HudBridge()
    hud.on_message = lambda text: hud.say(f"Ho ricevuto: {text}")
    plugins_dir = Path(__file__).resolve().parent.parent / "plugins"
    hud.set_plugins_from_dir(plugins_dir) if plugins_dir.is_dir() else hud.set_plugins(["gev_plugin", "demo"])
    print("HUD su", hud.start())
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        hud.stop()
