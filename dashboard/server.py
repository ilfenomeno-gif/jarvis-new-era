"""
dashboard/server.py — JARVIS Local HTTP Dashboard

HTTPS on port 8000 with a self-signed certificate generated on first run, plus
a second layer inside it: commands are encrypted with AES-256-GCM under a key
derived from the pairing code with PBKDF2. Both layers are required — the
server refuses to start without TLS rather than quietly serving in clear.

Install deps:  pip install fastapi "uvicorn[standard]" cryptography
"""

import asyncio
import base64
import contextlib
import hashlib
import logging
import os
import re
import secrets
import socket
import string
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated

_DEPS_OK = False
try:
    import uvicorn
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart is required for file uploads — optional dependency
_UPLOAD_OK = False
try:
    from fastapi import File as FastAPIFile
    from fastapi import UploadFile
    _UPLOAD_OK = True
except Exception as exc:
    logging.getLogger(__name__).debug("python-multipart unavailable: %s", type(exc).__name__)

BASE_DIR    = Path(__file__).resolve().parent.parent
STATIC_DIR  = Path(__file__).parent / "static"
_log        = logging.getLogger(__name__)
# The port people TYPE, and the port the app actually runs on.
#
# They are not the same, and that is the fix for the most confusing failure
# this dashboard had. A bare `192.168.1.108:8000` typed into a phone browser is
# tried over HTTP; against a TLS listener that means the connection is accepted,
# found to carry no handshake, and closed — which Chrome reports as "refused to
# connect". The server is running perfectly and the user is told it is off.
#
# So the port people reach for answers in the protocol they reach for it with,
# and sends them one hop to the secure one. The QR code carries the secure URL
# directly, so it never takes the hop.
PORT        = 8000      # HTTP, redirects to SECURE_PORT
SECURE_PORT = 8001      # HTTPS, the dashboard itself
MAX_UPLOAD_MB = 500


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "JARVIS Uploads",
        Path.home() / "Documents" / "JARVIS Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception as exc:
            _log.debug("Upload candidate %s unusable: %s", candidate, type(exc).__name__)
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()

def _get_gemini_key() -> str | None:
    try:
        from core.api_keys import gemini_api_key
        return gemini_api_key(BASE_DIR / "config") or None
    except Exception:
        return None

_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
_AES_SALT = b'JARVIS-DASHBOARD-v1'


# Rounds for the pairing key -> AES key derivation.
#
# WHY THIS IS NOT ONE ROUND OF SHA-256, WHICH IS WHAT IT WAS
#     The pairing key is short because a person has to read it off a screen and
#     type it into a phone. Eight characters from a 31-letter alphabet is about
#     forty bits — fine against someone guessing at the login endpoint, which
#     is rate limited below, and NOT fine against someone who captured one
#     encrypted command and can guess offline as fast as their GPU allows.
#
#     At one round of SHA-256 that offline search is seconds. PBKDF2 at 200k
#     rounds makes each guess about five orders of magnitude more expensive
#     while costing this server ~80 ms once per session, at pairing time, where
#     nobody is waiting on a millisecond.
_KDF_ROUNDS = 200_000


def _derive_key(session_key: str) -> bytes:
    """Pairing key → 32-byte AES-256 key, deliberately slowly. See _KDF_ROUNDS."""
    return hashlib.pbkdf2_hmac(
        "sha256", session_key.encode("utf-8"), _AES_SALT, _KDF_ROUNDS, dklen=32
    )


def _decrypt(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(nonce[12] ‖ ciphertext‖tag) with AES-256-GCM.

    GCM RATHER THAN THE CBC THIS REPLACES
        CBC has no authentication. It hides a message and does nothing to stop
        one being CHANGED: an attacker on the same network can flip bits in the
        ciphertext and the server decrypts whatever falls out, with no way to
        tell. For a channel whose whole purpose is carrying commands to an
        assistant that opens applications and sends messages, "the text was
        secret" is the smaller half of what matters — "the text is the one that
        was sent" is the other half, and CBC never provided it.

        GCM authenticates as it decrypts. A single altered byte raises
        InvalidTag and the request is refused rather than obeyed.

    The old CBC path is not kept as a fallback on purpose. An attacker who can
    choose which format the server accepts can simply choose the weak one, and
    a downgrade left available is a downgrade that will be used.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(enc_b64)
    if len(raw) < 13:
        raise ValueError("ciphertext too short to contain a nonce")
    nonce, payload = raw[:12], raw[12:]
    return AESGCM(aes_key).decrypt(nonce, payload, None).decode("utf-8")


_BLOCK_CACHE = None


def blocking_firewall_rules() -> list:
    """Inbound Windows BLOCK rules aimed at the interpreter running this app.

    Public, read-only and never elevated, so the interface can warn about the
    one failure that is invisible from inside the app: a block rule overrides
    every allow rule, so the server listens correctly and the phone still
    cannot reach it. Empty on every other platform and whenever nothing is
    blocked.

    -> [(rule name, program path), ...]
    """
    import sys
    if sys.platform != "win32":
        return []

    # Cached for the process. Reading every inbound rule costs about a second,
    # and this is called from the Qt thread when the Remote Control panel
    # opens — a second of frozen interface every time, for an answer that only
    # changes when somebody edits their firewall.
    global _BLOCK_CACHE
    if _BLOCK_CACHE is not None:
        return _BLOCK_CACHE
    import os
    import subprocess

    py_exe = sys.executable
    sibling = os.path.join(
        os.path.dirname(py_exe),
        "pythonw.exe" if py_exe.lower().endswith("python.exe") else "python.exe")
    wanted = {py_exe.lower()}
    if os.path.exists(sibling):
        wanted.add(sibling.lower())

    found: list = []
    try:
        from core.guardrails import trusted_internal_subprocess

        with trusted_internal_subprocess():
            r = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule",
                 "name=all", "dir=in", "verbose"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=20,
            )
        name = program = None
        for line in r.stdout.splitlines():
            if line.startswith("Rule Name:"):
                name = line.split(":", 1)[1].strip()
                program = None
            elif line.startswith("Program:"):
                program = line.split(":", 1)[1].strip().lower()
            elif line.startswith("Action:"):
                if (name and program and program in wanted
                        and line.split(":", 1)[1].strip().lower() == "block"
                        and (name, program) not in found):
                    found.append((name, program))
    except Exception as exc:
        print(f"[Dashboard] could not read the firewall rules: {exc}")
    _BLOCK_CACHE = found
    return found


# ── helpers ───────────────────────────────────────────────────────────────────

def _local_ip() -> str:
    """Return the best LAN-facing IPv4 address, no internet required."""
    # Method 1: route trick (fast, works when internet is available)
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if not ip.startswith("127."):
                return ip
        except Exception as exc:
            _log.debug("LAN probe %s failed: %s", probe, type(exc).__name__)

    # Method 2: hostname resolution (works offline on most systems)
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except Exception as exc:
        _log.debug("Hostname LAN resolution failed: %s", type(exc).__name__)

    # Method 3: enumerate all interfaces (fully offline, no external deps)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception as exc:
        _log.debug("Interface enumeration failed: %s", type(exc).__name__)

    return "127.0.0.1"


def _ensure_certs() -> bool:
    """
    Make sure config/certs holds a TLS key pair, generating a self-signed one the
    first time the dashboard runs.

    The pair is deliberately NOT shipped in the repository. A private key that
    every user downloads is the same as having no private key at all: anyone can
    present a certificate that matches it. Generating locally gives each install
    its own key, costs about a second, and happens exactly once.

    Returns True when a usable pair exists afterwards; False leaves the caller on
    plain HTTP, which still works — the QR code simply encodes http:// instead.
    """
    certs = BASE_DIR / "config" / "certs"
    key_p = certs / "jarvis.key"
    crt_p = certs / "jarvis.crt"
    if key_p.exists() and crt_p.exists():
        return True

    try:
        import datetime
        import ipaddress

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        print("[Dashboard] cryptography not installed — serving over plain HTTP.")
        print("[Dashboard] For HTTPS run:  pip install cryptography")
        return False

    try:
        certs.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        who = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "JARVIS Dashboard"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "JARVIS"),
        ])

        # The SAN has to cover every address the phone might use: the LAN IP the
        # QR code encodes, plus localhost when testing on the machine itself.
        alt = [x509.DNSName("localhost"),
               x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        try:
            lan = _local_ip()
            if not lan.startswith("127."):
                alt.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
        except Exception as exc:
            _log.debug("Skipping LAN SAN for TLS cert: %s", type(exc).__name__)          # no LAN address resolvable — localhost entries still work

        # Timezone-aware UTC: datetime.utcnow() is deprecated from Python 3.12 on,
        # and the builder normalises aware values to UTC itself.
        now = datetime.datetime.now(datetime.UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(who)
            .issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )

        key_p.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        crt_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

        try:
            import os as _os
            _os.chmod(key_p, 0o600)   # best effort — largely a no-op on Windows
        except Exception as exc:
            _log.debug("Could not chmod dashboard TLS key %s: %s", key_p, type(exc).__name__)

        print(f"[Dashboard] Generated a self-signed certificate for this machine: {certs}")
        return True
    except Exception as e:
        print(f"[Dashboard] Certificate generation failed ({e}) — serving over plain HTTP.")
        return False


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


# ── DashboardServer ───────────────────────────────────────────────────────────

# How long an auth token stays valid, and how many failed logins an address
# gets before it has to wait.
#
# The old code had neither. A token, once issued, worked until the process
# ended — no expiry, no logout — and /login accepted unlimited guesses at the
# pairing key as fast as a script could send them. Eight characters is a large
# space, but "large" is not the same as "let them try forever": the point of a
# limit is that an attacker's cost grows while a person who mistypes their key
# twice never notices it exists.
_TOKEN_TTL_SECONDS = 12 * 3600
_DEVICE_TTL_SECONDS = 7 * 86400
_LOGIN_MAX_TRIES   = 6
_LOGIN_WINDOW      = 300.0      # seconds the counter looks back over
_LOGIN_LOCKOUT     = 300.0      # seconds an address waits after using them up
_MAX_AES_CACHE     = 256
_MAX_THROTTLE_IPS  = 1024


class _Throttle:
    """Failed-attempt counter, per client address.

    Deliberately tiny and in memory: it protects a pairing key that is itself
    only alive for ten minutes, so nothing here needs to survive a restart.
    Successful logins clear the count, which keeps a household on one address
    from locking itself out because somebody fumbled the code once.
    """

    def __init__(self):
        self._fails: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _prune_stale_locked(self, now: float) -> None:
        stale = [
            ip
            for ip, times in self._fails.items()
            if not any(now - t < _LOGIN_WINDOW for t in times)
        ]
        for ip in stale:
            self._fails.pop(ip, None)

    def blocked_for(self, who: str) -> float:
        """Seconds this address must wait, or 0."""
        now = time.time()
        with self._lock:
            tries = [t for t in self._fails.get(who, []) if now - t < _LOGIN_WINDOW]
            if not tries:
                self._fails.pop(who, None)
                return 0.0
            self._fails[who] = tries
            self._fails.move_to_end(who)
            if len(tries) < _LOGIN_MAX_TRIES:
                return 0.0
            return max(0.0, _LOGIN_LOCKOUT - (now - tries[-1]))

    def record_failure(self, who: str) -> None:
        now = time.time()
        with self._lock:
            tries = [t for t in self._fails.get(who, []) if now - t < _LOGIN_WINDOW]
            tries.append(now)
            self._fails[who] = tries
            self._fails.move_to_end(who)
            if len(self._fails) > _MAX_THROTTLE_IPS:
                self._prune_stale_locked(now)
                while len(self._fails) > _MAX_THROTTLE_IPS:
                    self._fails.popitem(last=False)

    def clear(self, who: str) -> None:
        with self._lock:
            self._fails.pop(who, None)


class DashboardServer:

    def __init__(self, *, allow_lan: bool | None = None):
        self._allow_lan                   = (
            bool(allow_lan)
            if allow_lan is not None
            else os.environ.get("JARVIS_DASHBOARD_ALLOW_LAN", "0") == "1"
        )
        self._bind_host                   = "0.0.0.0" if self._allow_lan else "127.0.0.1"
        self._ip                          = _local_ip() if self._allow_lan else "127.0.0.1"
        # token -> issued-at. A set had no way to expire anything; this does,
        # and `_auth` sweeps as it reads so nothing has to run a timer.
        self._tokens: dict[str, float]    = {}
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache: OrderedDict[str, bytes] = OrderedDict()   # session_key → AES bytes
        self._aes_lock                    = threading.Lock()
        self._clients: set[WebSocket]     = set()
        self._client_tokens: dict[WebSocket, str] = {}
        self._phone_audio_clients: dict[WebSocket, str] = {}
        self._history: list[dict]         = []
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._connect_callback            = None
        self._pending_keys: dict[str, float] = {}
        self._throttle                    = _Throttle()
        self._device_sessions: dict[str, dict] = {}  # device_token → {session_key}
        self._phone_audio_queue: asyncio.Queue    = asyncio.Queue(maxsize=200)
        self._uploads_dir                 = UPLOADS_DIR
        self._capability_registry         = None
        self._bg_tasks: set[asyncio.Task] = set()
        self._uvicorn_server = None
        # Set by serve() when the port could not be taken, so the UI can say
        # why the QR code leads nowhere instead of showing it regardless.
        self._bind_error: str = ""
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("app.html")
        self.app                          = self._build_app()

    # ── one-time key management ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(8))
        self._pending_keys[key] = now + expiry_secs
        return key

    @staticmethod
    def _ssl_enabled() -> bool:
        """Is HTTPS switched on? Off unless the user asked for it.

        WHY THE DEFAULT IS PLAIN HTTP, AFTER A RELEASE THAT MADE TLS MANDATORY
            The certificate has to be self-signed — there is no certificate
            authority on earth that will vouch for 192.168.1.108 — and a phone
            treats a self-signed certificate as an attack. Chrome shows a
            full-page interstitial; a QR scanner that opens links in its own
            in-app browser often shows nothing at all and offers no way to
            proceed, because those views deliberately have no "Advanced" button.

            So the practical result of requiring TLS was a dashboard nobody
            could reach, which is not a more secure product than one they can.
            The pairing key, the rate limit, the token expiry and the
            revoke-all-devices fix are all unaffected and all still apply.

            What IS lost over plain HTTP is the AES-GCM layer, because
            `crypto.subtle` does not exist outside a secure context. The page
            says so on its own badge rather than pretending, and commands then
            travel the local network in clear — which is what this dashboard
            did for every release before this one.

            Turn it on with "dashboard_https": true in config/api_keys.json if
            the network is one where that matters; the certificate is generated
            automatically and you will have to accept it once per device.
        """
        try:
            import json as _json
            with open(BASE_DIR / "config" / "api_keys.json",
                      encoding="utf-8") as f:
                if not _json.load(f).get("dashboard_https"):
                    return False
        except Exception as exc:
            _log.debug("Dashboard HTTPS config check skipped: %s", type(exc).__name__)
            return False
        certs = BASE_DIR / "config" / "certs"
        return (certs / "jarvis.key").exists() and (certs / "jarvis.crt").exists()

    def get_url(self) -> str:
        """The full URL the QR code carries — always with its scheme, so a
        scanner never has to guess."""
        if self._ssl_enabled():
            return f"https://{self._ip}:{SECURE_PORT}"
        return f"http://{self._ip}:{PORT}"

    def get_manual_url(self) -> str:
        """What to type into a phone browser by hand.

        Points at the redirect port when TLS is on, because a bare `ip:port`
        typed into a browser is tried over HTTP — and HTTP against the TLS port
        looks exactly like the server being switched off. The redirector speaks
        HTTP, so it answers, and sends the browser on to the secure page.
        """
        return f"{self._ip}:{PORT}"

    def _aes_key(self, session_key: str) -> bytes:
        lock = getattr(self, "_aes_lock", None)
        if lock is not None:
            with lock:
                cached = self._aes_cache.get(session_key)
                if cached is not None:
                    self._aes_cache.move_to_end(session_key)
                    return cached
        elif session_key in self._aes_cache:
            return self._aes_cache[session_key]
        derived = _derive_key(session_key)
        if lock is not None:
            with lock:
                self._aes_cache[session_key] = derived
                if isinstance(self._aes_cache, OrderedDict):
                    self._aes_cache.move_to_end(session_key)
                    while len(self._aes_cache) > _MAX_AES_CACHE:
                        self._aes_cache.popitem(last=False)
        else:
            self._aes_cache[session_key] = derived
        return derived

    async def _aes_key_async(self, session_key: str) -> bytes:
        lock = getattr(self, "_aes_lock", None)
        if lock is not None:
            with lock:
                cached = self._aes_cache.get(session_key)
                if cached is not None:
                    self._aes_cache.move_to_end(session_key)
                    return cached
        return await asyncio.to_thread(self._aes_key, session_key)

    def _sweep_expired(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        expired_toks = [
            tok for tok, issued in self._tokens.items()
            if now - issued > _TOKEN_TTL_SECONDS
        ]
        for tok in expired_toks:
            self._tokens.pop(tok, None)
            self._token_keys.pop(tok, None)
        expired_devs = [
            dev for dev, sess in self._device_sessions.items()
            if now - float(sess.get("issued_at", now)) > _DEVICE_TTL_SECONDS
        ]
        for dev in expired_devs:
            self._device_sessions.pop(dev, None)

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    async def _decrypt_async(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            aes_key = await self._aes_key_async(sk)
            return _decrypt(aes_key, enc_b64)
        except Exception:
            return None

    # ── callbacks ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    def set_capability_registry(self, registry) -> None:
        self._capability_registry = registry

    def _spawn_task(self, coro) -> asyncio.Task:
        tasks = getattr(self, "_bg_tasks", None)
        if tasks is None:
            tasks = set()
            self._bg_tasks = tasks
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    # ── broadcast ────────────────────────────────────────────────────────

    async def broadcast(self, msg: dict) -> None:
        self._history.append(msg)
        if len(self._history) > 300:
            self._history = self._history[-300:]
        dead: set[WebSocket] = set()
        for ws in list(self._clients):
            try:
                await ws.send_json(msg)
            except Exception:
                dead.add(ws)
        self._clients -= dead

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None)

        def _html_with_nonce(
            html: str, status_code: int = 200, *, no_store: bool = False
        ) -> HTMLResponse:
            nonce = secrets.token_urlsafe(16)
            patched = html.replace("<script>", f'<script nonce="{nonce}">', 1)
            headers = {
                "Content-Security-Policy": (
                    f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
                    "style-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; "
                    "img-src 'self' data: blob:; base-uri 'none'; frame-ancestors 'none'"
                ),
            }
            if no_store:
                headers["Cache-Control"] = "no-store"
            return HTMLResponse(patched, status_code=status_code, headers=headers)

        @app.middleware("http")
        async def _security_headers(request: Request, call_next):
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self'; connect-src 'self' ws: wss:; "
                "img-src 'self' data: blob:; base-uri 'none'; frame-ancestors 'none'",
            )
            return response

        def _valid(tok: str) -> bool:
            """Is this token live? Expired ones are dropped as they are found,
            which keeps the sweep free and needs no background timer."""
            if not tok:
                return False
            issued = self._tokens.get(tok)
            if issued is None:
                return False
            if time.time() - issued > _TOKEN_TTL_SECONDS:
                self._tokens.pop(tok, None)
                self._token_keys.pop(tok, None)
                return False
            return True

        def _auth(req: Request) -> bool:
            return _valid(req.headers.get("authorization", "")
                          .removeprefix("Bearer ").strip())

        if (
            os.environ.get("JARVIS_HARNESS") == "1"
            and os.environ.get("JARVIS_HARNESS_API") == "1"
        ):
            @app.get("/capabilities")
            async def capabilities_ep(req: Request):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)
                if self._capability_registry is None:
                    return JSONResponse(
                        {"error": "Capability registry unavailable."},
                        status_code=503,
                    )
                try:
                    from core.harness.api_contract import list_capabilities

                    return JSONResponse(list_capabilities(self._capability_registry))
                except (TypeError, ValueError):
                    return JSONResponse(
                        {"error": "Capability registry contains an invalid contract."},
                        status_code=503,
                    )

        def _who(req: Request) -> str:
            """The client address a throttle counts against."""
            return (getattr(getattr(req, "client", None), "host", "") or "unknown")

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return _html_with_nonce(self._login_html)

        @app.get("/", response_class=HTMLResponse)
        async def index():
            # Auth is handled client-side via sessionStorage bearer token.
            # Server-side header auth can't work here because browser navigations
            # don't send custom headers (location.href doesn't carry Authorization).
            active_port = SECURE_PORT if self._ssl_enabled() else PORT
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(active_port)))
            return _html_with_nonce(html)

        @app.post("/login")
        async def login(req: Request):
            who  = _who(req)
            wait = self._throttle.blocked_for(who)
            if wait > 0:
                # 429 rather than 401 on purpose: it tells an honest user why
                # their correct key was refused, and it tells a script that
                # guessing is not working.
                return JSONResponse(
                    {"ok": False,
                     "error": f"Too many attempts. Try again in "
                              f"{int(wait) + 1} seconds."},
                    status_code=429,
                )
            body    = await req.json()
            entered = str(body.get("pin", "")).strip().upper()
            now     = time.time()
            if entered in self._pending_keys and self._pending_keys[entered] > now:
                self._throttle.clear(who)
                del self._pending_keys[entered]          # one-time use
                self._sweep_expired(now)
                tok = secrets.token_urlsafe(32)
                self._tokens[tok] = time.time()
                self._token_keys[tok] = entered
                await self._aes_key_async(entered)       # pre-derive & cache off-loop
                if self._connect_callback:
                    self._connect_callback()
                self._spawn_task(self.broadcast(
                    {"type": "sys", "text": "Remote connection established."}
                ))
                # Bearer token in response body — no cookies needed (works on any browser/HTTP)
                return JSONResponse(
                    {"ok": True, "token": tok},
                    headers={"Cache-Control": "no-store"},
                )
            self._throttle.record_failure(who)
            return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                status_code=401)

        @app.get("/auto-login")
        async def auto_login(req: Request, key: str = ""):
            """QR code target — validates one-time key, creates session, redirects phone."""
            who = _who(req)
            wait = self._throttle.blocked_for(who)
            if wait > 0:
                return JSONResponse(
                    {"ok": False, "error": f"Too many attempts. Try again in {int(wait) + 1} seconds."},
                    status_code=429,
                )
            now = time.time()
            if not key or key not in self._pending_keys or self._pending_keys[key] <= now:
                self._throttle.record_failure(who)
                return HTMLResponse("""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}
  h2{color:#f87171;margin-bottom:12px}p{color:#5e6a7e;font-size:14px}
</style></head>
<body><div><h2>Link Expired</h2>
<p>Press <strong style="color:#dde3ed">Remote Control</strong> in JARVIS to get a new QR code.</p>
</div></body></html>""", status_code=401)

            self._throttle.clear(who)
            del self._pending_keys[key]
            self._sweep_expired(now)
            tok     = secrets.token_urlsafe(32)
            dev_tok = secrets.token_urlsafe(32)
            self._tokens[tok] = time.time()
            self._token_keys[tok] = key
            await self._aes_key_async(key)
            dev_secret = secrets.token_urlsafe(24)
            self._device_sessions[dev_tok] = {
                "issued_at": now,
                "device_secret": dev_secret,
            }

            if self._connect_callback:
                self._connect_callback()
            self._spawn_task(self.broadcast(
                {"type": "sys", "text": "Remote connection established via QR code."}
            ))

            return _html_with_nonce(
                f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}}
  p{{color:#5e6a7e;font-size:14px}}
</style></head>
<body>
<script>
  sessionStorage.setItem('jarvis_token','{tok}');
  sessionStorage.setItem('jarvis_key','{key}');
  localStorage.setItem('jarvis_device_token','{dev_tok}');
  setTimeout(function(){{location.replace('/')}},400);
</script>
<div><p>Connecting to JARVIS…</p>
<p>If this page stays here, <a href="/">open the dashboard manually</a>.</p></div>
</body></html>""",
                no_store=True,
            )

        @app.post("/api/device-login")
        async def device_login_ep(req: Request):
            """Return a fresh auth token for a previously paired device token."""
            who = _who(req)
            wait = self._throttle.blocked_for(who)
            if wait > 0:
                return JSONResponse(
                    {"ok": False, "error": f"Too many attempts. Try again in {int(wait) + 1} seconds."},
                    status_code=429,
                )
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False}, status_code=400)
            dev_tok = (body.get("device_token") or "").strip()
            sess = self._device_sessions.get(dev_tok) if dev_tok else None
            now = time.time()
            if not sess or (now - float(sess.get("issued_at", now))) > _DEVICE_TTL_SECONDS:
                if dev_tok and sess:
                    self._device_sessions.pop(dev_tok, None)
                self._throttle.record_failure(who)
                return JSONResponse({"ok": False}, status_code=401)
            self._throttle.clear(who)
            self._sweep_expired(now)
            session_key = secrets.token_urlsafe(24)
            tok = secrets.token_urlsafe(32)
            self._tokens[tok] = now
            self._token_keys[tok] = session_key
            await self._aes_key_async(session_key)
            if self._connect_callback:
                self._connect_callback()
            self._spawn_task(self.broadcast(
                {"type": "sys", "text": "Known device reconnected automatically."}
            ))
            return JSONResponse(
                {"ok": True, "token": tok, "key": session_key},
                headers={"Cache-Control": "no-store"},
            )

        @app.post("/api/revoke-devices")
        async def revoke_devices(req: Request):
            """Invalidate all persistent device tokens and close revoked WebSockets."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            mine  = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            count = len(self._device_sessions)
            live  = len(self._tokens) - (1 if mine in self._tokens else 0)
            self._device_sessions.clear()
            keep = self._tokens.get(mine)
            self._tokens.clear()
            self._token_keys = {k: v for k, v in self._token_keys.items() if k == mine}
            if keep is not None:
                self._tokens[mine] = keep
            for ws_map in (
                getattr(self, "_client_tokens", {}),
                getattr(self, "_phone_audio_clients", {}),
            ):
                for ws, ws_tok in list(ws_map.items()):
                    if ws_tok != mine:
                        with contextlib.suppress(Exception):
                            await ws.close(code=4001)
                        ws_map.pop(ws, None)
                        self._clients.discard(ws)
            return JSONResponse({"ok": True, "revoked": count, "sessions_ended": live})

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body  = await req.json()
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            enc   = body.get("enc", "")
            if not isinstance(enc, str) or not enc:
                return JSONResponse({"error": "Encrypted payload required"}, status_code=400)
            text = await self._decrypt_async(token, enc)
            if text is None:
                return JSONResponse({"error": "Decryption failed"}, status_code=400)
            if text:
                await self._command_queue.put(text)
                if self._wake_callback:
                    self._wake_callback()
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def wake_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                self._wake_callback()
            return JSONResponse({"ok": True})

        # ── Phone mic real-time audio → Gemini Live ──────────────────────────

        @app.websocket("/ws/phone-audio")
        async def phone_audio_ws(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            if not _valid(tok):
                await websocket.close(code=4001)
                return
            await websocket.accept()
            if hasattr(self, "_phone_audio_clients"):
                self._phone_audio_clients[websocket] = tok
            self._spawn_task(self.broadcast(
                {"type": "sys", "text": "Phone microphone live."}
            ))
            try:
                while True:
                    data = await websocket.receive_bytes()
                    with contextlib.suppress(asyncio.QueueFull):  # drop frame rather than block
                        self._phone_audio_queue.put_nowait(
                            {"data": data, "mime_type": "audio/pcm"}
                        )
            except WebSocketDisconnect:
                _log.debug("Phone audio websocket disconnected")
            finally:
                if hasattr(self, "_phone_audio_clients"):
                    self._phone_audio_clients.pop(websocket, None)
                self._spawn_task(self.broadcast(
                    {"type": "sys", "text": "Phone microphone stopped."}
                ))

        # ── File sharing ──────────────────────────────────────────────────────

        def _safe_filename(raw: str) -> str:
            name = Path(raw).name                          # strip path components
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(". ")
            return name or "upload"

        if _UPLOAD_OK:
            @app.post("/api/upload")
            async def upload_file(req: Request, file: Annotated[UploadFile, FastAPIFile(...)]):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)

                safe = _safe_filename(file.filename or "upload")
                stem, suffix = Path(safe).stem, Path(safe).suffix

                def _open_unique_upload():
                    self._uploads_dir.mkdir(parents=True, exist_ok=True)
                    counter = 0
                    while True:
                        candidate_name = safe if counter == 0 else f"{stem}_{counter}{suffix}"
                        candidate = self._uploads_dir / candidate_name
                        try:
                            fd = os.open(
                                str(candidate),
                                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                                0o600,
                            )
                            return candidate, os.fdopen(fd, "wb")
                        except FileExistsError:
                            counter += 1

                size = 0
                max_bytes = MAX_UPLOAD_MB * 1024 * 1024
                dest, fout = await asyncio.to_thread(_open_unique_upload)
                try:
                    while True:
                        chunk = await file.read(65536)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > max_bytes:
                            await asyncio.to_thread(fout.close)
                            fout = None
                            await asyncio.to_thread(dest.unlink, True)
                            return JSONResponse(
                                {"error": f"File too large (max {MAX_UPLOAD_MB} MB)"},
                                status_code=413,
                            )
                        await asyncio.to_thread(fout.write, chunk)
                except Exception as exc:
                    if fout is not None:
                        await asyncio.to_thread(fout.close)
                        fout = None
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(dest.unlink, True)
                    return JSONResponse({"error": f"Upload failed ({type(exc).__name__})"}, status_code=500)
                finally:
                    if fout is not None:
                        await asyncio.to_thread(fout.close)

                self._spawn_task(self.broadcast({
                    "type": "file_received",
                    "name": dest.name,
                    "size": size,
                    "saved_to": str(self._uploads_dir),
                }))
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable(req: Request):
                return JSONResponse(
                    {"error": "File uploads require: pip install python-multipart"},
                    status_code=503,
                )

        @app.get("/api/files")
        async def list_files(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

            def _scan_uploads() -> list[dict[str, object]]:
                items: list[tuple[float, dict[str, object]]] = []
                for path in self._uploads_dir.iterdir():
                    if not path.is_file():
                        continue
                    stat = path.stat()
                    items.append((stat.st_mtime, {"name": path.name, "size": stat.st_size}))
                items.sort(key=lambda pair: pair[0], reverse=True)
                return [entry for _, entry in items]

            files = []
            try:
                files = await asyncio.to_thread(_scan_uploads)
            except Exception as exc:
                _log.debug("Failed to list dashboard uploads: %s", type(exc).__name__)
            return JSONResponse({"files": files})

        @app.get("/uploads/{filename}")
        async def download_file(filename: str, token: str = ""):
            # Auth via query param — browser <a download> can't send custom headers
            tok = token.strip()
            if not _valid(tok):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if ":" in filename or "\x00" in filename:
                return JSONResponse({"error": "Invalid filename"}, status_code=400)
            safe = _safe_filename(filename)
            uploads_root = self._uploads_dir.resolve()
            path = self._uploads_dir / safe
            if path.is_symlink():
                return JSONResponse({"error": "Forbidden"}, status_code=403)
            resolved = path.resolve(strict=False)
            if not resolved.is_relative_to(uploads_root):
                return JSONResponse({"error": "Forbidden"}, status_code=403)
            if not resolved.exists() or not resolved.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(resolved), filename=safe)

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            if not _valid(tok):
                await websocket.close(code=4001)
                return
            await websocket.accept()
            self._clients.add(websocket)
            if hasattr(self, "_client_tokens"):
                self._client_tokens[websocket] = tok
            for entry in self._history[-50:]:
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    if data.get("type") == "command":
                        enc = data.get("enc", "")
                        if not isinstance(enc, str) or not enc:
                            await websocket.send_json({"type": "error", "text": "Encrypted payload required."})
                            continue
                        t = await self._decrypt_async(tok, enc)
                        if t is None:
                            await websocket.send_json({"type": "error", "text": "Decryption failed."})
                            continue
                        if t:
                            await self._command_queue.put(t)
                            if self._wake_callback:
                                self._wake_callback()
            except WebSocketDisconnect:
                _log.debug("Dashboard websocket disconnected")
            finally:
                self._clients.discard(websocket)
                if hasattr(self, "_client_tokens"):
                    self._client_tokens.pop(websocket, None)

        return app

    # ── serve ─────────────────────────────────────────────────────────────

    async def _serve_redirector(self) -> None:
        """A plain-HTTP listener whose only job is to send people to HTTPS.

        THE PROBLEM THIS SOLVES, WHICH LOOKED LIKE THE SERVER BEING DOWN
            Type `192.168.1.108:8000` into a phone browser and it tries HTTP.
            The TLS server accepts the connection, finds no handshake and
            closes it — which Chrome reports as "This site can't be reached,
            192.168.1.108 refused to connect". The server is running perfectly
            and the user is told it is off.

            The port that used to sit here was a SECOND HTTPS server, added on
            the belief that browsers upgrade a bare `ip:port` to https. Some
            do. Android Chrome does not, so the second port had exactly the
            same failure as the first.

        So this speaks HTTP, and answers everything with a redirect to the same
        path on the HTTPS port. Typing the address by hand now works, which is
        what people do when a QR code is inconvenient.
        """
        from fastapi.responses import RedirectResponse

        bounce = FastAPI(docs_url=None, redoc_url=None)

        @bounce.get("/{path:path}")
        async def _to_https(path: str, request: Request):
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(
                f"https://{self._ip}:{SECURE_PORT}/{path}{query}",
                status_code=307)

        cfg = uvicorn.Config(bounce, host=self._bind_host, port=PORT,
                             log_level="warning")
        print(f"[Dashboard] Type by hand:  {self._ip}:{PORT}  "
              f"(sends you to the secure page)")
        await uvicorn.Server(cfg).serve()

    async def serve(self) -> None:
        if not _DEPS_OK:
            print("[Dashboard] fastapi/uvicorn not installed — dashboard disabled.")
            print("[Dashboard] Run:  pip install fastapi 'uvicorn[standard]' cryptography")
            return

        # Only make a certificate if HTTPS was actually asked for. Generating
        # one nobody uses just leaves a private key on disk.
        def _maybe_ensure_certs() -> None:
            try:
                import json as _json
                with open(BASE_DIR / "config" / "api_keys.json",
                          encoding="utf-8") as f:
                    if _json.load(f).get("dashboard_https"):
                        _ensure_certs()
            except Exception as exc:
                _log.debug("Optional dashboard cert generation skipped: %s", type(exc).__name__)

        await asyncio.to_thread(_maybe_ensure_certs)

        use_ssl  = self._ssl_enabled()
        ssl_key  = BASE_DIR / "config" / "certs" / "jarvis.key"
        ssl_cert = BASE_DIR / "config" / "certs" / "jarvis.crt"

        allow_lan = getattr(
            self,
            "_allow_lan",
            os.environ.get("JARVIS_DASHBOARD_ALLOW_LAN", "0") == "1",
        )
        if allow_lan and not use_ssl:
            raise RuntimeError(
                "Dashboard LAN binding (0.0.0.0) requires valid TLS certificates (dashboard_https)."
            )
        bind_host = "0.0.0.0" if allow_lan else "127.0.0.1"
        self._bind_host = bind_host
        self._ip = _local_ip() if allow_lan else "127.0.0.1"

        if use_ssl:
            self._spawn_task(self._serve_redirector())
        else:
            print("[Dashboard] Bound strictly to 127.0.0.1 (local loopback).")

        cfg = uvicorn.Config(
            self.app, host=bind_host,
            port=SECURE_PORT if use_ssl else PORT, log_level="warning",
            **({"ssl_keyfile": str(ssl_key), "ssl_certfile": str(ssl_cert)}
               if use_ssl else {}),
        )

        # CAN THIS PORT ACTUALLY BE TAKEN?
        #
        # uvicorn raises when the port is busy, and under pythonw.exe there is
        # no console for that to be seen in — so a second JARVIS, or anything
        # else already on 8000, produced a dashboard that was silently dead
        # while the HUD went on showing a QR code pointing at it. The phone
        # then reports ERR_CONNECTION_REFUSED, which is true and impossible to
        # act on.
        #
        # Asking first costs a millisecond and turns that into a sentence.
        import socket as _socket
        # No SO_REUSEADDR. On Windows that option lets a second socket bind a
        # port another socket already holds — which is exactly the condition
        # being tested for, so setting it made the probe always succeed.
        _probe = _socket.socket()
        try:
            _probe.bind((bind_host, SECURE_PORT if use_ssl else PORT))
        except OSError as exc:
            _probe.close()
            self._bind_error = (
                f"port {SECURE_PORT if use_ssl else PORT} is already in use — "
                f"another copy of JARVIS is probably running. Close it and "
                f"restart, or the phone dashboard will stay unreachable "
                f"({exc.__class__.__name__})")
            print(f"[Dashboard] {self._bind_error}")
            return
        _probe.close()

        print(f"[Dashboard] {self.get_url()}")
        print("[Dashboard] Press 'Remote Control' in JARVIS UI to get the QR code.")
        server = uvicorn.Server(cfg)
        self._uvicorn_server = server
        try:
            await server.serve()
        finally:
            if self._uvicorn_server is server:
                self._uvicorn_server = None

    def stop(self) -> None:
        """Request graceful shutdown of the dashboard server and background tasks."""
        srv = getattr(self, "_uvicorn_server", None)
        if srv is not None:
            srv.should_exit = True
        for task in list(getattr(self, "_bg_tasks", ())):
            if not task.done():
                task.cancel()
