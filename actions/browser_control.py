
from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import ipaddress
import json
import os
import platform
import shutil
import socket
import subprocess
import threading
import time
import weakref
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlsplit

from playwright.async_api import (
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeout,
)

_OS = platform.system()   # "Windows" | "Darwin" | "Linux"

def _normalize_url(url: str) -> str:
    """
    Bare words like "instagram" → "https://instagram.com"
    Domains like "instagram.com" → "https://instagram.com"
    Full URLs pass through unchanged.
    """
    url = url.strip()
    if not url:
        return "about:blank"
    if "://" in url:
        return url
    # Reject scheme-like prefixes such as javascript:, data:, file:, vbscript:
    head = url.split(":", 1)[0].lower()
    if ":" in url and head.isalpha():
        return url
    # No dot at all → assume .com  (e.g. "instagram" → "instagram.com")
    if "." not in url:
        url = url + ".com"
    return "https://" + url


_BLOCKED_METADATA_HOSTS = frozenset(
    {"metadata.google.internal", "metadata.goog", "169.254.169.254", "fd00:ec2::254"}
)
_ALLOWED_LOCALHOST_PORTS = frozenset({8000, 8001, 4173, 3000, 5173, 8080})


def _is_forbidden_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_private: bool
) -> bool:
    mapped = getattr(ip_obj, "ipv4_mapped", None)
    if mapped is not None:
        return _is_forbidden_ip(mapped, allow_private=allow_private)
    if ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_reserved:
        return True
    if ip_obj.is_loopback and not allow_private:
        return True
    if ip_obj.is_private and not allow_private:
        return True
    return False


def _validate_navigation_url(url: str) -> str:
    """Normalize and enforce http:// or https:// navigation URLs only."""
    normalized = _normalize_url(url)
    parsed = urlsplit(normalized)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(
            f"Blocked unsafe URL scheme ({scheme or 'missing'}): only http/https are allowed."
        )
    host = parsed.hostname.rstrip(".").lower()
    allow_private = os.environ.get("JARVIS_BROWSER_ALLOW_PRIVATE_NETWORK", "0") == "1"
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValueError(
            f"Blocked unsafe URL host ({host}): cloud metadata endpoint is not allowed."
        )
    if host == "localhost":
        if not allow_private and parsed.port not in _ALLOWED_LOCALHOST_PORTS:
            raise ValueError(
                f"Blocked unsafe URL target ({host}:{parsed.port}): loopback port is not allowed."
            )
        return normalized

    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj, allow_private=allow_private):
            raise ValueError(
                f"Blocked unsafe URL IP ({host}): private or loopback network targets are not allowed."
            )
        return normalized

    try:
        addr_infos = socket.getaddrinfo(host, None)
    except OSError:
        addr_infos = []
    for info in addr_infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        if _is_forbidden_ip(resolved_ip, allow_private=allow_private):
            raise ValueError(
                f"Blocked unsafe URL host ({host}): resolves to private or loopback address."
            )
    return normalized


def _user_agent() -> str:
    if _OS == "Windows":
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    if _OS == "Darwin":
        return (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    return (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )


def _real_profile_dir(browser: str) -> str:
    home  = Path.home()
    local = os.environ.get("LOCALAPPDATA", "")
    roam  = os.environ.get("APPDATA", "")

    candidates: list[Path] = []

    if _OS == "Windows":
        m = {
            "chrome":   [Path(local) / "Google"          / "Chrome"          / "User Data"],
            "edge":     [Path(local) / "Microsoft"        / "Edge"            / "User Data"],
            "brave":    [Path(local) / "BraveSoftware"    / "Brave-Browser"   / "User Data"],
            "vivaldi":  [Path(local) / "Vivaldi"          / "User Data"],
            "opera":    [Path(roam)  / "Opera Software"   / "Opera Stable",
                         Path(local) / "Opera Software"   / "Opera Stable"],
            "operagx":  [Path(roam)  / "Opera Software"   / "Opera GX Stable",
                         Path(local) / "Opera Software"   / "Opera GX Stable"],
        }
        candidates = m.get(browser, [])

    elif _OS == "Darwin":
        lib = home / "Library" / "Application Support"
        m = {
            "chrome":   [lib / "Google"             / "Chrome"],
            "edge":     [lib / "Microsoft Edge"],
            "brave":    [lib / "BraveSoftware"       / "Brave-Browser"],
            "vivaldi":  [lib / "Vivaldi"],
            "opera":    [lib / "com.operasoftware.Opera"],
            "operagx":  [lib / "com.operasoftware.OperaGX"],
        }
        candidates = m.get(browser, [])

    elif _OS == "Linux":
        cfg = home / ".config"
        m = {
            "chrome":   [cfg / "google-chrome", cfg / "chromium"],
            "edge":     [cfg / "microsoft-edge"],
            "brave":    [cfg / "BraveSoftware" / "Brave-Browser"],
            "vivaldi":  [cfg / "vivaldi"],
            "opera":    [cfg / "opera"],
            "operagx":  [cfg / "opera-gx"],
        }
        candidates = m.get(browser, [])

    for p in candidates:
        if p.exists():
            print(f"[Browser] ✅ Real profile found for {browser}: {p}")
            return str(p)

    fallback = home / ".jarvis_profiles" / browser
    fallback.mkdir(parents=True, exist_ok=True)
    print(f"[Browser] ⚠️  Real profile not found for {browser}, using: {fallback}")
    return str(fallback)

def _firefox_profile_dir() -> str | None:
    home = Path.home()

    if _OS == "Windows":
        base = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox"
    elif _OS == "Darwin":
        base = home / "Library" / "Application Support" / "Firefox"
    else:
        base = home / ".mozilla" / "firefox"

    ini = base / "profiles.ini"
    if not ini.exists():
        return None

    current: dict[str, str] = {}
    default_path: str | None = None

    for line in ini.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("["):
            p = current.get("Path", "")
            if p and current.get("Default") == "1":
                is_rel = current.get("IsRelative", "1") == "1"
                default_path = str(base / p) if is_rel else p
            current = {}
        elif "=" in line:
            k, _, v = line.partition("=")
            current[k.strip()] = v.strip()

    p = current.get("Path", "")
    if p and current.get("Default") == "1":
        is_rel = current.get("IsRelative", "1") == "1"
        default_path = str(base / p) if is_rel else p

    if default_path and Path(default_path).exists():
        print(f"[Browser] Firefox real profile: {default_path}")
        return default_path
    return None

def _find_opera_windows() -> str | None:
    local  = os.environ.get("LOCALAPPDATA", "")
    prog   = os.environ.get("PROGRAMFILES", "")
    prog86 = os.environ.get("PROGRAMFILES(X86)", "")

    candidates = [
        Path(local)  / "Programs" / "Opera"    / "opera.exe",
        Path(local)  / "Programs" / "Opera GX" / "opera.exe",
        Path(prog)   / "Opera"    / "opera.exe",
        Path(prog86) / "Opera"    / "opera.exe",
    ]
    for p in candidates:
        if p.exists():
            print(f"[Browser] Opera found at: {p}")
            return str(p)

    try:
        import winreg
        keys = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
            r"SOFTWARE\Clients\StartMenuInternet\OperaStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\OperaGXStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\opera\shell\open\command",
        ]
        for key_path in keys:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    k   = winreg.OpenKey(hive, key_path)
                    val = winreg.QueryValue(k, None)
                    winreg.CloseKey(k)
                    exe = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        print(f"[Browser] Opera found via registry: {exe}")
                        return exe
                except Exception:
                    continue
    except Exception:
        pass

    return shutil.which("opera") or None

def _find_exe_windows(prog_name: str) -> str | None:
    try:
        import winreg
        paths_to_try = [
            rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{prog_name}.exe",
            rf"SOFTWARE\Clients\StartMenuInternet\{prog_name}\shell\open\command",
        ]
        for key_path in paths_to_try:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    k   = winreg.OpenKey(hive, key_path)
                    val = winreg.QueryValue(k, None)
                    winreg.CloseKey(k)
                    exe = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        return exe
                except Exception:
                    continue
    except Exception:
        pass
    return None

_BROWSER_SPECS: dict[str, dict] = {
    "Windows": {
        "chrome":   {"engine": "chromium", "channel": "chrome",  "bins": []},
        "edge":     {"engine": "chromium", "channel": "msedge",  "bins": []},
        "firefox":  {"engine": "firefox",  "channel": None,      "bins": ["firefox.exe"]},
        "opera":    {"engine": "chromium", "channel": None,      "bins": ["opera.exe"],  "special": "opera_windows"},
        "operagx":  {"engine": "chromium", "channel": None,      "bins": [],             "special": "opera_windows"},
        "brave":    {"engine": "chromium", "channel": None,      "bins": ["brave.exe"]},
        "vivaldi":  {"engine": "chromium", "channel": None,      "bins": ["vivaldi.exe"]},
        "safari":   None,
    },
    "Darwin": {
        "chrome":   {"engine": "chromium", "channel": "chrome",  "bins": []},
        "edge":     {"engine": "chromium", "channel": "msedge",  "bins": ["microsoft-edge"]},
        "firefox":  {"engine": "firefox",  "channel": None,      "bins": ["firefox"]},
        "opera":    {"engine": "chromium", "channel": None,      "bins": ["opera"]},
        "operagx":  {"engine": "chromium", "channel": None,      "bins": ["opera"]},
        "brave":    {"engine": "chromium", "channel": None,      "bins": ["brave browser", "brave"]},
        "vivaldi":  {"engine": "chromium", "channel": None,      "bins": ["vivaldi"]},
        "safari":   {"engine": "webkit",   "channel": None,      "bins": []},
    },
    "Linux": {
        "chrome":   {"engine": "chromium", "channel": None,
                     "bins": ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"]},
        "edge":     {"engine": "chromium", "channel": None,
                     "bins": ["microsoft-edge", "microsoft-edge-stable"]},
        "firefox":  {"engine": "firefox",  "channel": None, "bins": ["firefox"]},
        "opera":    {"engine": "chromium", "channel": None, "bins": ["opera", "opera-stable"]},
        "operagx":  {"engine": "chromium", "channel": None, "bins": ["opera", "opera-stable"]},
        "brave":    {"engine": "chromium", "channel": None, "bins": ["brave-browser", "brave"]},
        "vivaldi":  {"engine": "chromium", "channel": None, "bins": ["vivaldi-stable", "vivaldi"]},
        "safari":   None,
    },
}

_ALIASES: dict[str, str] = {
    "google chrome":   "chrome",
    "google-chrome":   "chrome",
    "microsoft edge":  "edge",
    "ms edge":         "edge",
    "msedge":          "edge",
    "mozilla firefox": "firefox",
    "opera gx":        "operagx",
    "opera_gx":        "operagx",
}


def _resolve_browser(name: str) -> dict | None:
    name   = _ALIASES.get(name.lower().strip(), name.lower().strip())
    os_map = _BROWSER_SPECS.get(_OS, {})
    spec   = os_map.get(name)
    if spec is None:
        return None

    engine  = spec["engine"]
    channel = spec.get("channel")
    bins    = spec.get("bins", [])
    exe     = None

    if spec.get("special") == "opera_windows":
        exe = _find_opera_windows()
        if not exe:
            print("[Browser] ⚠️  Opera executable not found on Windows.")
        return {"engine": engine, "exe": exe, "channel": channel}

    for b in bins:
        found = shutil.which(b)
        if found:
            exe = found
            break

    if not exe and _OS == "Darwin":
        app_names = {
            "chrome":  ["Google Chrome.app"],
            "edge":    ["Microsoft Edge.app"],
            "firefox": ["Firefox.app"],
            "opera":   ["Opera.app", "Opera GX.app"],
            "brave":   ["Brave Browser.app"],
            "vivaldi": ["Vivaldi.app"],
        }
        for app in app_names.get(name, []):
            app_dir = Path("/Applications") / app / "Contents" / "MacOS"
            if app_dir.exists():
                found_bins = list(app_dir.iterdir())
                if found_bins:
                    exe = str(found_bins[0])
                    break

    if not exe and _OS == "Windows" and not channel:
        exe = _find_exe_windows(name)

    return {"engine": engine, "exe": exe, "channel": channel}


def _detect_default_browser() -> str:
    try:
        if _OS == "Windows":
            import winreg
            k = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations"
                r"\UrlAssociations\http\UserChoice",
            )
            prog_id = winreg.QueryValueEx(k, "ProgId")[0].lower()
            winreg.CloseKey(k)
            for kw in ("edge", "firefox", "opera", "brave", "vivaldi", "chrome"):
                if kw in prog_id:
                    return kw
        elif _OS == "Darwin":
            out = subprocess.run(
                ["defaults", "read",
                 "com.apple.LaunchServices/com.apple.launchservices.secure",
                 "LSHandlers"],
                capture_output=True, text=True, timeout=5,
            ).stdout.lower()
            for kw in ("firefox", "opera", "brave", "vivaldi", "safari", "chrome", "edge"):
                if kw in out:
                    return kw
        elif _OS == "Linux":
            out = subprocess.run(
                ["xdg-settings", "get", "default-web-browser"],
                capture_output=True, text=True, timeout=5,
            ).stdout.lower()
            for kw in ("firefox", "opera", "brave", "vivaldi", "chrome", "edge"):
                if kw in out:
                    return kw
    except Exception:
        pass
    return "chrome"


_SEARCH_ENGINES: dict[str, str] = {
    "google":     "https://www.google.com/search?q=",
    "bing":       "https://www.bing.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "yandex":     "https://yandex.com/search/?text=",
}

_MAC_APP_NAMES: dict[str, str] = {
    "chrome":  "Google Chrome",
    "edge":    "Microsoft Edge",
    "firefox": "Firefox",
    "opera":   "Opera",
    "operagx": "Opera GX",
    "brave":   "Brave Browser",
    "vivaldi": "Vivaldi",
    "safari":  "Safari",
}

# Windows registry lookup names for browsers whose spec has no explicit binary
_WIN_EXE_HINTS: dict[str, str] = {"chrome": "chrome", "edge": "msedge"}


def _open_native(url: str, browser_name: str | None) -> str:
    if url and url.strip():
        try:
            url = _validate_navigation_url(url)
        except ValueError as exc:
            return f"Blocked unsafe URL: {exc}"
    else:
        url = ""

    name = None
    if browser_name:
        name = _ALIASES.get(browser_name.lower().strip(), browser_name.lower().strip())
    elif not url:
        # URL yok → sadece pencere açılacak; varsayılan tarayıcının exe'si gerekir
        name = _detect_default_browser()

    # Specific browser → launch its own executable, exactly like the user would.
    if name:
        if _OS == "Darwin":
            app = _MAC_APP_NAMES.get(name)
            if app:
                cmd = ["open", "-a", app] + ([url] if url else [])
                try:
                    subprocess.run(cmd, check=True, timeout=10)
                    return f"Opened in {name}: {url}" if url else f"Opened {name}."
                except Exception as e:
                    print(f"[Browser] 'open -a {app}' failed ({e}), trying binary…")

        spec = _resolve_browser(name)
        exe  = spec.get("exe") if spec else None
        if not exe and _OS == "Windows":
            if name in ("opera", "operagx"):
                exe = _find_opera_windows()
            else:
                exe = _find_exe_windows(_WIN_EXE_HINTS.get(name, name))
        if exe:
            exe_str = str(exe)
            if any(ch in exe_str for ch in ("&", "|", ";", "`", "\n", "\r")):
                return f"Blocked unsafe browser executable path for {name}."
            if ("\\" in exe_str or "/" in exe_str) and not Path(exe_str).is_file():
                exe = None
        if exe:
            from core.guardrails import trusted_internal_subprocess

            try:
                with trusted_internal_subprocess():
                    subprocess.Popen(
                        [exe, url] if url else [exe],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                return f"Opened in {name}: {url}" if url else f"Opened {name}."
            except Exception as e:
                print(f"[Browser] Native launch failed for {name}: {e}")
        print(f"[Browser] '{name}' not found — falling back to default browser.")

    if not url:
        return "Could not find a browser to open."

    # Default browser via the OS — exactly like the user clicking a link.
    try:
        if _OS == "Windows":
            os.startfile(url)                       # ShellExecute → default browser
        elif _OS == "Darwin":
            subprocess.run(["open", url], check=True, timeout=10)
        else:
            subprocess.Popen(
                ["xdg-open", url],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        return f"Opened in your default browser: {url}"
    except Exception:
        try:
            if webbrowser.open(url):
                return f"Opened in your default browser: {url}"
        except Exception:
            pass
        return f"Could not open a browser for: {url}"


class _BrowserSession:
    """
    Bir tarayıcı örneği için tam oturum.
    Tüm tarayıcılar launch_persistent_context ile gerçek profil üzerinde açılır.
    """

    def __init__(self, browser_name: str):
        self.browser_name = browser_name
        self._spec        = _resolve_browser(browser_name)

        self._loop:    asyncio.AbstractEventLoop | None = None
        self._thread:  threading.Thread | None          = None
        self._ready    = threading.Event()

        self._pw:      Playwright     | None = None
        self._context: BrowserContext | None = None
        self._page:    Page           | None = None
        self._watched_pages: weakref.WeakSet[Page] = weakref.WeakSet()
        self._diagnostics: dict[str, list[dict[str, Any] | str]] = {
            "network_responses": [],
            "dom_errors": [],
            "console_errors": [],
        }

    def _record_diagnostic(self, category: str, value: dict[str, Any] | str) -> None:
        records = self._diagnostics[category]
        records.append(value)
        del records[:-50]

    def _watch_page(self, page: Page) -> None:
        if page in self._watched_pages:
            return
        self._watched_pages.add(page)
        page.on(
            "response",
            lambda response: self._record_diagnostic(
                "network_responses",
                {
                    "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                    "method": response.request.method,
                    "url": response.url.split("?", 1)[0][:2048],
                    "status": response.status,
                },
            ),
        )
        page.on(
            "requestfailed",
            lambda request: self._record_diagnostic(
                "network_responses",
                {
                    "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                    "method": request.method,
                    "url": request.url.split("?", 1)[0][:2048],
                    "failure": (request.failure or "request failed")[:1000],
                },
            ),
        )
        page.on(
            "console",
            lambda message: self._record_diagnostic(
                "console_errors",
                f"{datetime.now(UTC).isoformat(timespec='milliseconds')} "
                f"{message.type}: {message.text[:2000]}",
            )
            if message.type == "error"
            else None,
        )
        page.on(
            "pageerror",
            lambda error: self._record_diagnostic(
                "dom_errors",
                f"{datetime.now(UTC).isoformat(timespec='milliseconds')} {str(error)[:2000]}"
            ),
        )

    async def diagnostics(self, *, clear: bool = False) -> dict[str, list[Any]]:
        page = await self._get_page()
        self._watch_page(page)
        snapshot = {key: list(values) for key, values in self._diagnostics.items()}
        if clear:
            for values in self._diagnostics.values():
                values.clear()
        return snapshot

    async def wait(self, seconds: float = 1.0) -> str:
        if not 0 <= seconds <= 10:
            raise ValueError("Browser wait must be between 0 and 10 seconds.")
        await asyncio.sleep(seconds)
        return f"Waited {seconds:g}s."

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name=f"BrowserThread-{self.browser_name}",
        )
        self._thread.start()
        self._ready.wait(timeout=20)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._async_init())
        self._ready.set()
        self._loop.run_forever()

    async def _async_init(self):
        self._pw = await async_playwright().start()

    def run(self, coro, timeout: int = 60) -> str:
        if not self._loop:
            raise RuntimeError(f"Session for '{self.browser_name}' not started.")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def close(self):
        loop = getattr(self, "_loop", None)
        thread = getattr(self, "_thread", None)
        if loop is not None:
            with contextlib.suppress(Exception):
                asyncio.run_coroutine_threadsafe(self._async_close(), loop).result(10)
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=5.0)
        self._watched_pages.clear()
        self._loop = None
        self._thread = None

    async def _async_close(self):
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
        if self._pw:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._context = self._page = None

    async def _adopt_page(self) -> Page:
        """
        launch_persistent_context zaten bir başlangıç sekmesi açar.
        Yeni bir boş sekme (about:blank) açmak yerine o sekmeyi devralır —
        böylece kullanıcı fazladan boş sekme görmez.
        """
        await asyncio.sleep(0.3)
        pages = self._context.pages
        return pages[0] if pages else await self._context.new_page()

    async def _launch(self):
        """
        Tarayıcıyı gerçek kullanıcı profiliyle başlatır.
        Context zaten açıksa hiçbir şey yapmaz.
        """
        if self._context is not None:
            return

        if self._spec is None:
            raise RuntimeError(
                f"'{self.browser_name}' bu platformda ({_OS}) desteklenmiyor."
            )

        engine_name = self._spec["engine"]
        exe         = self._spec["exe"]
        channel     = self._spec["channel"]
        engine_obj  = getattr(self._pw, engine_name)

        if engine_name == "firefox":
            profile = _firefox_profile_dir() or str(
                Path.home() / ".jarvis_profiles" / "firefox"
            )
            kwargs: dict = {
                "headless":    False,
                "slow_mo":     0,
                "viewport":    None,
                "no_viewport": True,
                "timeout":     25_000,
            }
            if exe:
                kwargs["executable_path"] = exe
            try:
                self._context = await engine_obj.launch_persistent_context(profile, **kwargs)
            except Exception as e:
                print(f"[Browser] Firefox real profile failed ({e}), using JARVIS profile")
                jarvis = str(Path.home() / ".jarvis_profiles" / "firefox_jarvis")
                Path(jarvis).mkdir(parents=True, exist_ok=True)
                self._context = await engine_obj.launch_persistent_context(jarvis, **kwargs)

            self._page = await self._adopt_page()
            print("[Browser] ✅ Firefox launched")
            return

        if engine_name == "webkit":
            safari_profile = str(Path.home() / ".jarvis_profiles" / "safari")
            Path(safari_profile).mkdir(parents=True, exist_ok=True)
            kwargs = {
                "headless":    False,
                "slow_mo":     0,
                "viewport":    None,
                "no_viewport": True,
                "timeout":     25_000,
            }
            self._context = await engine_obj.launch_persistent_context(safari_profile, **kwargs)
            self._page = await self._adopt_page()
            print("[Browser] ✅ Safari launched")
            return

        profile = _real_profile_dir(self.browser_name)

        kwargs = {
            "headless":    False,
            "slow_mo":     0,
            "viewport":    None,
            "no_viewport": True,
            "timeout":     25_000,
            "args": [
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--disable-default-apps",
                "--no-default-browser-check",
            ],
        }

        if exe:
            kwargs["executable_path"] = exe
        elif channel:
            kwargs["channel"] = channel

        label = (
            f"{self.browser_name}"
            + (f"/{channel}" if channel else "")
            + (f" @ {exe}" if exe else "")
        )

        try:
            self._context = await engine_obj.launch_persistent_context(profile, **kwargs)
            self._page = await self._adopt_page()
            print(f"[Browser] ✅ Launched [{label}] profile={profile}")
            return
        except Exception as e:
            print(f"[Browser] ⚠️  Real profile failed for {label}: {e}")

        # Gerçek profil açılamadı (tarayıcı zaten açık / kilitli profil / yeni
        # Chrome sürümleri otomasyonla gerçek profili engelliyor). Kalıcı
        # JARVIS otomasyon profiline geçilir — buraya bir kez giriş yapılan
        # hesaplar sonraki oturumlarda da açık kalır.
        jarvis_profile = str(Path.home() / ".jarvis_profiles" / self.browser_name)
        Path(jarvis_profile).mkdir(parents=True, exist_ok=True)
        print(f"[Browser] Retrying with JARVIS profile: {jarvis_profile}")

        try:
            self._context = await engine_obj.launch_persistent_context(jarvis_profile, **kwargs)
            self._page = await self._adopt_page()
            print(f"[Browser] ✅ Launched [{label}] with JARVIS profile "
                  f"(sign-ins persist across sessions)")
        except Exception as e2:
            raise RuntimeError(f"Could not launch {self.browser_name}: {e2}") from e2


    async def _get_page(self) -> Page:
        await self._launch()
        # If somehow page got closed, open a fresh one
        if self._page is None or self._page.is_closed():
            self._page = await self._context.new_page()
            await asyncio.sleep(0.2)
        self._watch_page(self._page)
        return self._page

    async def go_to(self, url: str) -> str:
        try:
            url = _validate_navigation_url(url)
        except ValueError as exc:
            return f"Blocked unsafe URL: {exc}"
        page     = await self._get_page()
        prev_url = page.url

        async def _do_goto(p: Page) -> str:
            """Attempt navigation and return the resulting URL (may still be blank)."""
            try:
                await p.goto(url, wait_until="domcontentloaded", timeout=30_000)
                await asyncio.sleep(0.3)
            except PlaywrightTimeout:
                pass   # page may have partially loaded — check URL below
            except Exception as e:
                print(f"[Browser] goto exception (non-fatal): {e}")
            return p.url

        result_url = await _do_goto(page)

        if result_url in ("about:blank", "", None, prev_url) and prev_url in ("about:blank", "", None):
            print(f"[Browser] Still blank after goto — retrying on new tab: {url}")
            try:
                new_page   = await self._context.new_page()
                self._page = new_page
                result_url = await _do_goto(new_page)
            except Exception as e:
                print(f"[Browser] New-tab retry failed: {e}")

        if result_url and result_url not in ("about:blank", "", None):
            return f"Opened: {result_url}"
        return f"Could not open: {url}"

    async def search(self, query: str, engine: str = "google") -> str:
        base = _SEARCH_ENGINES.get(engine.lower(), _SEARCH_ENGINES["google"])
        return await self.go_to(base + quote_plus(query))

    async def click(self, selector: str = None, text: str = None) -> str:
        page = await self._get_page()
        try:
            if text:
                await page.get_by_text(text, exact=False).first.click(timeout=8_000)
                return f"Clicked text: '{text}'"
            if selector:
                await page.click(selector, timeout=8_000)
                return f"Clicked selector: {selector}"
            return "No selector or text provided."
        except PlaywrightTimeout:
            return "Element not found (timeout)."
        except Exception as e:
            return f"Click error: {e}"

    async def type_text(self, selector: str = None, text: str = "",
                        clear_first: bool = True) -> str:
        page = await self._get_page()
        try:
            el = page.locator(selector).first if selector else page.locator(":focus")
            if clear_first:
                await el.clear()
            await el.type(text, delay=50)
            return "Text typed."
        except Exception as e:
            try:
                import asyncio

                import pyautogui
                import pyperclip
                pyperclip.copy(text)
                await asyncio.sleep(0.5)
                pyautogui.hotkey('ctrl', 'v') if _OS == "Windows" or _OS == "Linux" else pyautogui.hotkey('command', 'v')
                return "Text typed via clipboard fallback."
            except ImportError:
                return f"Type error: {e}. Fallback failed: pyautogui/pyperclip not installed."
            except Exception as fallback_e:
                return f"Type error: {e}. Fallback error: {fallback_e}"

    async def scroll(self, direction: str = "down", amount: int = 500) -> str:
        page = await self._get_page()
        try:
            y = amount if direction == "down" else -amount
            await page.mouse.wheel(0, y)
            return f"Scrolled {direction}."
        except Exception as e:
            return f"Scroll error: {e}"

    async def press(self, key: str) -> str:
        page = await self._get_page()
        try:
            await page.keyboard.press(key)
            return f"Pressed: {key}"
        except Exception as e:
            return f"Key error: {e}"

    async def get_text(self) -> str:
        page = await self._get_page()
        try:
            text = await page.inner_text("body")
            return text[:4_000]
        except Exception as e:
            return f"Could not get page text: {e}"

    async def get_url(self) -> str:
        page = await self._get_page()
        return page.url

    async def fill_form(self, fields: dict) -> str:
        page    = await self._get_page()
        results = []
        for selector, value in fields.items():
            try:
                el = page.locator(selector).first
                await el.clear()
                await el.type(str(value), delay=40)
                results.append(f"✓ {selector}")
            except Exception as e:
                results.append(f"✗ {selector}: {e}")
        return "Form filled: " + ", ".join(results)

    async def smart_click(self, description: str) -> str:
        page = await self._get_page()
        for role in ("button", "link", "searchbox", "textbox", "menuitem", "tab"):
            try:
                loc = page.get_by_role(role, name=description)
                if await loc.count() > 0:
                    await loc.first.click(timeout=5_000)
                    return f"Clicked ({role}): '{description}'"
            except Exception:
                pass
        for attempt in (
            lambda: page.get_by_text(description, exact=False).first.click(timeout=5_000),
            lambda: page.get_by_placeholder(description, exact=False).first.click(timeout=5_000),
            lambda: page.locator(
                f'[alt*="{description}" i],[title*="{description}" i],'
                f'[aria-label*="{description}" i]'
            ).first.click(timeout=5_000),
        ):
            try:
                await attempt()
                return f"Clicked: '{description}'"
            except Exception:
                pass
        return f"Could not find element: '{description}'"

    async def smart_type(self, description: str, text: str) -> str:
        page = await self._get_page()
        candidates = [
            ("placeholder", page.get_by_placeholder(description, exact=False)),
            ("label",       page.get_by_label(description, exact=False)),
            ("role",        page.get_by_role("textbox", name=description)),
            ("searchbox",   page.get_by_role("searchbox")),
            ("combobox",    page.get_by_role("combobox", name=description)),
        ]
        for method, loc in candidates:
            try:
                el = loc.first
                if await el.count() == 0:
                    continue
                await el.clear()
                await el.type(text, delay=50)
                return f"Typed into ({method}): '{description}'"
            except Exception:
                continue
        return f"Could not find input: '{description}'"

    @staticmethod
    async def _page_title(page: Page) -> str:
        try:
            title = page.title()
            if asyncio.iscoroutine(title):
                return str(await title)
            return str(title or "")
        except Exception:
            return ""

    async def _action_result(
        self,
        ok: bool,
        page: Page | None,
        *,
        matched_selector: str = "",
        error: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": bool(ok),
            "url_after": str(getattr(page, "url", "") or "") if page else "",
            "title_after": await self._page_title(page) if page else "",
            "matched_selector": matched_selector,
            "error": error,
        }
        if extra:
            payload.update(extra)
        return payload

    async def _resolve_locator(
        self,
        page: Page,
        *,
        selector: str | None = None,
        text: str | None = None,
        role: str | None = None,
        label: str | None = None,
        placeholder: str | None = None,
        timeout_ms: int = 8_000,
    ) -> tuple[Any | None, str]:
        """Try semantic locators first, then CSS/XPath, waiting for visible state."""
        attempts: list[tuple[str, Any]] = []
        if role and text:
            attempts.append((f"role={role}[name={text!r}]", page.get_by_role(role, name=text)))
        if label:
            attempts.append((f"label={label!r}", page.get_by_label(label, exact=False)))
        if placeholder:
            attempts.append(
                (f"placeholder={placeholder!r}", page.get_by_placeholder(placeholder, exact=False))
            )
        if text and not role:
            for r in ("button", "link", "menuitem", "tab"):
                attempts.append((f"role={r}[name={text!r}]", page.get_by_role(r, name=text)))
            attempts.append((f"text={text!r}", page.get_by_text(text, exact=False)))
        if selector:
            attempts.append((f"selector={selector}", page.locator(selector)))

        per_try = max(300, int(timeout_ms // max(1, len(attempts))))
        for desc, raw_loc in attempts:
            try:
                loc = raw_loc.first
                if hasattr(loc, "count") and await loc.count() == 0:
                    continue
                if hasattr(loc, "wait_for"):
                    await loc.wait_for(state="visible", timeout=per_try)
                return loc, desc
            except Exception:
                continue
        return None, ""

    async def click_structured(
        self,
        selector: str | None = None,
        text: str | None = None,
        *,
        role: str | None = None,
        label: str | None = None,
        timeout_ms: int = 8_000,
    ) -> dict[str, Any]:
        page = await self._get_page()
        try:
            loc, matched = await self._resolve_locator(
                page, selector=selector, text=text, role=role, label=label, timeout_ms=timeout_ms,
            )
            if loc is None:
                return await self._action_result(
                    False, page, error="Element not found or not visible before timeout.",
                )
            if hasattr(loc, "scroll_into_view_if_needed"):
                await loc.scroll_into_view_if_needed()
            await loc.click(timeout=timeout_ms)
            return await self._action_result(True, page, matched_selector=matched)
        except Exception as exc:
            return await self._action_result(False, page, error=f"Click error: {exc}")

    async def scroll_structured(
        self,
        direction: str = "down",
        amount: int = 500,
        *,
        mode: str = "pixels",
        target: str | None = None,
        timeout_ms: int = 8_000,
    ) -> dict[str, Any]:
        page = await self._get_page()
        dir_norm = direction.lower().strip()
        sign = -1 if dir_norm in {"up", "left"} else 1
        try:
            if mode == "element" or target:
                loc, matched = await self._resolve_locator(
                    page, selector=target, text=target, timeout_ms=timeout_ms,
                )
                if loc is None:
                    return await self._action_result(
                        False, page, error=f"Scroll target not found: {target}",
                    )
                await loc.scroll_into_view_if_needed()
                return await self._action_result(True, page, matched_selector=matched)
            if mode == "page":
                delta = sign * int(await page.evaluate("() => Math.max(window.innerHeight * 0.85, 300)"))
            else:
                delta = sign * abs(int(amount))
            await page.mouse.wheel(0, delta)
            return await self._action_result(
                True, page, matched_selector=f"viewport:{mode}:{delta}",
            )
        except Exception as exc:
            return await self._action_result(False, page, error=f"Scroll error: {exc}")

    async def fill_form_structured(
        self,
        fields: dict,
        *,
        verify: bool = True,
        timeout_ms: int = 8_000,
    ) -> dict[str, Any]:
        page = await self._get_page()
        filled: list[str] = []
        failed: dict[str, str] = {}
        matched_list: list[str] = []
        for field_key, raw_val in (fields or {}).items():
            target_val = str(raw_val)
            loc, matched = await self._resolve_locator(
                page,
                selector=field_key if any(c in field_key for c in "#.[>=") else None,
                label=field_key,
                placeholder=field_key,
                timeout_ms=timeout_ms,
            )
            if loc is None:
                loc, matched = await self._resolve_locator(
                    page, selector=field_key, timeout_ms=timeout_ms,
                )
            if loc is None:
                failed[field_key] = "field not found"
                continue
            try:
                if hasattr(loc, "scroll_into_view_if_needed"):
                    await loc.scroll_into_view_if_needed()
                if hasattr(loc, "fill"):
                    await loc.fill(target_val)
                else:
                    await loc.clear()
                    await loc.type(target_val, delay=30)
                if verify and hasattr(loc, "input_value"):
                    actual = await loc.input_value()
                    if actual != target_val:
                        failed[field_key] = f"value mismatch: got {actual!r}"
                        continue
                filled.append(field_key)
                matched_list.append(matched)
            except Exception as exc:
                failed[field_key] = str(exc)
        return await self._action_result(
            ok=len(filled) > 0 and not failed,
            page=page,
            matched_selector=", ".join(matched_list),
            error="" if not failed else f"Failed fields: {', '.join(failed)}",
            extra={"filled": filled, "failed": failed},
        )

    async def extract_dom(self, max_bytes: int = 16_000) -> dict[str, Any]:
        page = await self._get_page()
        cap = max(512, min(int(max_bytes), 64_000))
        try:
            raw = await page.evaluate(
                """() => ({
                    url: location.href,
                    title: document.title || '',
                    text_excerpt: (document.body ? document.body.innerText : '').slice(0, 4000),
                    links: Array.from(document.querySelectorAll('a[href]')).slice(0, 30).map(a => ({
                        text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 80),
                        href: a.href
                    })),
                    buttons: Array.from(document.querySelectorAll('button,input[type=submit],[role=button]')).slice(0, 25).map(b => (
                        b.innerText || b.value || b.getAttribute('aria-label') || ''
                    ).trim().slice(0, 80)),
                    inputs: Array.from(document.querySelectorAll('input,textarea,select')).slice(0, 25).map(i => ({
                        name: i.name || i.id || '',
                        type: i.type || i.tagName.toLowerCase(),
                        placeholder: i.placeholder || ''
                    }))
                })"""
            )
            snapshot = dict(raw or {})
        except Exception as exc:
            return await self._action_result(False, page, error=f"extract_dom error: {exc}")

        encoded = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
        if len(encoded) > cap:
            text_val = str(snapshot.get("text_excerpt", ""))
            while len(encoded) > cap and len(text_val) > 0:
                text_val = text_val[: max(0, len(text_val) // 2)]
                snapshot["text_excerpt"] = text_val
                encoded = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            if len(encoded) > cap:
                snapshot["links"] = snapshot.get("links", [])[:5]
                snapshot["buttons"] = snapshot.get("buttons", [])[:5]
                snapshot["inputs"] = snapshot.get("inputs", [])[:5]
        return await self._action_result(True, page, extra={"dom": snapshot})

    async def new_tab(self, url: str = "") -> str:
        if url and url.strip():
            url = _validate_navigation_url(url)
        page = await self._get_page()
        ctx  = page.context
        new  = await ctx.new_page()
        self._page = new
        if url:
            return await self.go_to(url)
        return "New tab opened."

    async def close_tab(self) -> str:
        page = self._page
        if page and not page.is_closed():
            ctx   = page.context
            await page.close()
            pages = ctx.pages
            self._page = pages[-1] if pages else None
            return "Tab closed."
        return "No active tab to close."

    async def screenshot(self, path: str = None) -> str:
        if path is not None and str(path).strip():
            from core.guardrails import resolve_safe_path

            try:
                resolved = resolve_safe_path(
                    path,
                    allow_config_dir=False,
                    allow_plugin_dir=False,
                    allow_policy_file=False,
                )
            except PermissionError as exc:
                return f"Screenshot error: {exc}"
            if resolved.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                return "Screenshot error: path must use .png, .jpg, or .jpeg extension."
            save_path = str(resolved)
        else:
            save_path = str(Path.home() / "Desktop" / "jarvis_screenshot.png")
        page = await self._get_page()
        try:
            await page.screenshot(path=save_path, full_page=False)
            return f"Screenshot saved: {save_path}"
        except Exception as e:
            return f"Screenshot error: {e}"

    async def back(self) -> str:
        page = await self._get_page()
        try:
            await page.go_back(timeout=10_000)
            return f"Navigated back: {page.url}"
        except Exception as e:
            return f"Back error: {e}"

    async def forward(self) -> str:
        page = await self._get_page()
        try:
            await page.go_forward(timeout=10_000)
            return f"Navigated forward: {page.url}"
        except Exception as e:
            return f"Forward error: {e}"

    async def reload(self) -> str:
        page = await self._get_page()
        try:
            await page.reload(timeout=15_000)
            return f"Page reloaded: {page.url}"
        except Exception as e:
            return f"Reload error: {e}"

    async def close_browser(self) -> str:
        await self._async_close()
        return f"{self.browser_name} closed."

class _SessionRegistry:
    """Tüm aktif tarayıcı oturumlarını yönetir."""

    def __init__(self):
        self._sessions:        dict[str, _BrowserSession] = {}
        self._active_browser:  str                        = ""
        self._lock             = threading.Lock()
        self._last_native_url: str                        = ""

    def has(self, browser_name: str | None = None) -> bool:
        """Bu tarayıcı için (veya hiç) aktif bir otomasyon oturumu var mı?"""
        with self._lock:
            if not browser_name:
                return bool(self._sessions)
            name = _ALIASES.get(browser_name.lower().strip(), browser_name.lower().strip())
            return name in self._sessions

    def note_native_url(self, url: str) -> None:
        self._last_native_url = url

    def pop_native_url(self) -> str:
        """Son native açılan URL'yi bir kez döndürür (tekrarı önlemek için tüketilir)."""
        url, self._last_native_url = self._last_native_url, ""
        return url

    def _get_or_create(self, browser_name: str) -> _BrowserSession:
        with self._lock:
            if browser_name not in self._sessions:
                sess = _BrowserSession(browser_name)
                sess.start()
                self._sessions[browser_name] = sess
                print(f"[Registry] New session: {browser_name}")
            return self._sessions[browser_name]

    def get(self, browser_name: str | None = None) -> _BrowserSession:
        if not browser_name:
            browser_name = self._active_browser or _detect_default_browser()
        browser_name = _ALIASES.get(browser_name.lower().strip(), browser_name.lower().strip())
        sess = self._get_or_create(browser_name)
        self._active_browser = browser_name
        return sess

    def switch(self, browser_name: str) -> str:
        browser_name = _ALIASES.get(browser_name.lower().strip(), browser_name.lower().strip())
        self._get_or_create(browser_name)
        self._active_browser = browser_name
        return f"Active browser → {browser_name}"

    def close_one(self, browser_name: str) -> str:
        with self._lock:
            sess = self._sessions.pop(browser_name, None)
        if sess:
            sess.close()
            if self._active_browser == browser_name:
                self._active_browser = ""
            return f"{browser_name} closed."
        return f"No active session for: {browser_name}"

    def close_all(self) -> str:
        with self._lock:
            names    = list(self._sessions.keys())
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._active_browser = ""
        for s in sessions:
            try:
                s.close()
            except Exception:
                pass
        return "All browsers closed: " + (", ".join(names) if names else "none")

    def list_sessions(self) -> str:
        with self._lock:
            if not self._sessions:
                return "No active browser sessions."
            lines = []
            for name in self._sessions:
                marker = " ◀ active" if name == self._active_browser else ""
                lines.append(f"  • {name}{marker}")
            return "Open browsers:\n" + "\n".join(lines)


_registry = _SessionRegistry()
_magnifier_process: subprocess.Popen | None = None
_magnifier_lock = threading.Lock()

def _activate_chrome_window() -> None:
    """Focus a Chrome window before sending a keyboard shortcut to it."""
    try:
        import pygetwindow
    except ImportError as exc:
        raise RuntimeError(
            "Chrome zoom requires pygetwindow. Install it with `pip install pygetwindow`."
        ) from exc

    windows = [
        window
        for window in pygetwindow.getWindowsWithTitle("Chrome")
        if "chrome" in window.title.casefold()
    ]
    if not windows:
        raise RuntimeError("No open Google Chrome window was found.")

    window = windows[0]
    if window.isMinimized:
        window.restore()
    window.activate()
    time.sleep(0.5)

    active_window = pygetwindow.getActiveWindow()
    if active_window is None or "chrome" not in active_window.title.casefold():
        raise RuntimeError("Could not bring Google Chrome to the foreground.")


def _send_chrome_zoom(direction: str) -> str:
    shortcuts = {
        "in": ("ctrl", "+"),
        "out": ("ctrl", "-"),
        "reset": ("ctrl", "0"),
    }
    if direction not in shortcuts:
        raise ValueError(f"Unsupported Chrome zoom direction: {direction}")

    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError(
            "Chrome zoom requires pyautogui. Install it with `pip install pyautogui`."
        ) from exc

    _activate_chrome_window()
    pyautogui.hotkey(*shortcuts[direction])
    return {
        "in": "Chrome zoom increased.",
        "out": "Chrome zoom decreased.",
        "reset": "Chrome zoom reset.",
    }[direction]


def _control_windows_magnifier(enabled: bool) -> str:
    global _magnifier_process

    if _OS != "Windows":
        raise RuntimeError("The Windows screen magnifier is only available on Windows.")
    with _magnifier_lock:
        if enabled:
            if _magnifier_process is not None and _magnifier_process.poll() is None:
                return "Windows Magnifier is already running."
            from core.guardrails import trusted_internal_subprocess

            with trusted_internal_subprocess():
                _magnifier_process = subprocess.Popen(
                    ["magnify.exe"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return "Windows Magnifier activated."

        process, _magnifier_process = _magnifier_process, None
        if process is None or process.poll() is not None:
            return (
                "Windows Magnifier was not started by Jarvis; "
                "left other Magnifier instances untouched."
            )
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        return "Windows Magnifier closed."


def browser_control(
    parameters:    dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params  = parameters or {}
    action  = params.get("action", "").lower().strip()
    browser = params.get("browser", "").lower().strip() or None
    result  = "Unknown action."

    if action == "switch":
        target = browser or params.get("target", "").lower().strip()
        result = _registry.switch(target) if target else "Please specify a browser."
        _log(player, result)
        return result

    if action == "list_browsers":
        result = _registry.list_sessions()
        _log(player, result)
        return result

    if action == "close_all":
        result = _registry.close_all()
        _log(player, result)
        return result

    if action in {"zoom_in", "zoom_out", "zoom_reset"}:
        try:
            result = _send_chrome_zoom(action.removeprefix("zoom_"))
        except Exception as exc:
            result = f"Browser error ({action}): {type(exc).__name__}: {exc}"
        _log(player, result)
        return result

    if action in {"magnifier_on", "magnifier_off"}:
        try:
            result = _control_windows_magnifier(action == "magnifier_on")
        except Exception as exc:
            result = f"Screen magnifier error: {type(exc).__name__}: {exc}"
        _log(player, result)
        return result

    if action == "close":
        target = browser or _registry._active_browser
        result = _registry.close_one(target) if target else "No browser specified."
        _log(player, result)
        return result

    # ── Gezinme HER ZAMAN native ─────────────────────────────────────────────
    # go_to / search / new_tab siteyi kullanıcının kendi tarayıcısında açar —
    # kendi profili, giriş yapılmış hesapları ve açılış sayfasıyla; tıpkı
    # kullanıcının kendisi açmış gibi. about:blank'li kontrollü pencere burada
    # asla açılmaz. Tek istisna: hâlihazırda süren bir otomasyon akışı varsa
    # gezinme o pencerede devam eder (çok adımlı görevler bölünmesin diye).
    if action in ("go_to", "search", "new_tab"):
        if _registry.has(browser):
            sess = _registry.get(browser)
            try:
                if action == "search":
                    result = sess.run(sess.search(params.get("query", ""),
                                                  params.get("engine", "google")))
                elif action == "new_tab":
                    result = sess.run(sess.new_tab(params.get("url", "")))
                else:
                    result = sess.run(sess.go_to(params.get("url", "")))
            except concurrent.futures.TimeoutError:
                result = f"Browser action '{action}' timed out (60s)."
            except Exception as e:
                result = f"Browser error ({action}): {e}"
            _log(player, result)
            return result

        if action == "search":
            base    = _SEARCH_ENGINES.get(params.get("engine", "google").lower(),
                                          _SEARCH_ENGINES["google"])
            nav_url = base + quote_plus(params.get("query", ""))
        else:
            nav_url = params.get("url", "").strip()

        result = _open_native(nav_url, browser)
        if result.startswith("Opened") and nav_url:
            _registry.note_native_url(_normalize_url(nav_url))
        _log(player, result)
        return result

    # ── Etkileşimli aksiyonlar (tıklama/yazma/okuma…) ────────────────────────
    # Bunlar fiziksel olarak kontrol edilebilir bir tarayıcı gerektirir;
    # yalnızca burada otomasyon penceresi açılır ve açılır açılmaz kullanıcının
    # son gezindiği sayfaya gider — boş sayfada beklemez.
    try:
        sess = _registry.get(browser)
    except Exception as e:
        result = f"Could not start browser session: {e}"
        _log(player, result)
        return result

    try:
        last = _registry.pop_native_url()
        if last:
            try:
                sess.run(sess.go_to(last))
            except Exception as e:
                print(f"[Browser] Could not resume last page ({last}): {e}")

        if action == "click":
            if params.get("structured"):
                result = json.dumps(
                    sess.run(
                        sess.click_structured(
                            params.get("selector"),
                            params.get("text"),
                            role=params.get("role"),
                            label=params.get("label"),
                        )
                    ),
                    ensure_ascii=False,
                )
            else:
                result = sess.run(sess.click(params.get("selector"), params.get("text")))
        elif action == "type":
            result = sess.run(sess.type_text(
                params.get("selector"), params.get("text", ""), params.get("clear_first", True)))
        elif action == "scroll":
            if params.get("structured"):
                result = json.dumps(
                    sess.run(
                        sess.scroll_structured(
                            params.get("direction", "down"),
                            int(params.get("amount", 500)),
                            mode=params.get("mode", "pixels"),
                            target=params.get("target"),
                        )
                    ),
                    ensure_ascii=False,
                )
            else:
                result = sess.run(sess.scroll(params.get("direction", "down"), int(params.get("amount", 500))))
        elif action == "fill_form":
            if params.get("structured"):
                result = json.dumps(
                    sess.run(sess.fill_form_structured(params.get("fields", {}))),
                    ensure_ascii=False,
                )
            else:
                result = sess.run(sess.fill_form(params.get("fields", {})))
        elif action == "extract_dom":
            result = json.dumps(
                sess.run(sess.extract_dom(int(params.get("max_bytes", 16_000)))),
                ensure_ascii=False,
            )
        elif action == "smart_click":
            result = sess.run(sess.smart_click(params.get("description", "")))
        elif action == "smart_type":
            result = sess.run(sess.smart_type(params.get("description", ""), params.get("text", "")))
        elif action == "get_text":
            result = sess.run(sess.get_text())
        elif action == "get_url":
            result = sess.run(sess.get_url())
        elif action == "get_diagnostics":
            result = json.dumps(sess.run(sess.diagnostics()), ensure_ascii=False)
        elif action == "clear_diagnostics":
            sess.run(sess.diagnostics(clear=True))
            result = "Browser diagnostics cleared."
        elif action == "wait":
            result = sess.run(sess.wait(float(params.get("seconds", 1.0))))
        elif action == "press":
            result = sess.run(sess.press(params.get("key", "Enter")))
        elif action == "close_tab":
            result = sess.run(sess.close_tab())
        elif action == "screenshot":
            result = sess.run(sess.screenshot(params.get("path")))
        elif action == "back":
            result = sess.run(sess.back())
        elif action == "forward":
            result = sess.run(sess.forward())
        elif action == "reload":
            result = sess.run(sess.reload())
        else:
            result = f"Unknown browser action: '{action}'"

    except concurrent.futures.TimeoutError:
        result = f"Browser action '{action}' timed out (60s)."
    except Exception as e:
        result = f"Browser error ({action}): {e}"

    _log(player, result)
    return result


def _log(player, text: str):
    short = str(text)[:80]
    print(f"[Browser] {short}")
    if player:
        player.write_log(f"[browser] {short[:60]}")


def read_active_page(
    parameters: dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Reads and summarizes the currently open browser page using visual screen analysis.
    
    If Playwright has an active session it uses DOM text. Otherwise it falls back
    to a Gemini-powered screenshot analysis of whatever is visible on screen right now.
    """
    params  = parameters or {}
    question = params.get("question", "What is on this page? Summarize it.").strip()
    browser  = params.get("browser", "").lower().strip() or None

    # ── Try Playwright DOM first (fast, accurate) ─────────────────────────────
    if _registry.has(browser):
        try:
            sess   = _registry.get(browser)
            result = sess.run(sess.get_text())
            if result and len(result) > 30:
                _log(player, f"[read_active_page] DOM text obtained ({len(result)} chars)")
                return result
        except Exception as e:
            _log(player, f"[read_active_page] DOM read failed: {e}, falling back to vision.")

    # ── Fall back to visual screenshot + Gemini ───────────────────────────────
    try:
        import io

        import PIL.Image
        from google import genai
        from google.genai import types as gtypes

        from actions.screen_processor import (
            GEMINI_VISION_MODEL,
            _capture_screen,
            _get_api_key,
        )

        image_bytes, _ = _capture_screen()
        img = PIL.Image.open(io.BytesIO(image_bytes))
        client = genai.Client(api_key=_get_api_key())
        response_obj = client.models.generate_content(
            model=GEMINI_VISION_MODEL,
            contents=[img, question],
            config=gtypes.GenerateContentConfig(temperature=0.2),
        )
        result = response_obj.text.strip()
        _log(player, f"[read_active_page] Vision result: {result[:80]}")
        return result
    except Exception as e:
        msg = f"Could not read the active browser page: {e}"
        _log(player, msg)
        return msg