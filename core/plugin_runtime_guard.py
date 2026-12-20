"""Runtime guard for auto-generated plugins (installed inside the sandbox worker, never in the assistant).

The AST guard (``core.plugin_guard``) is a static filter and can be sidestepped through any re-exported module on
an allowed one (``urllib.request.os``...). This guard enforces the same policy on what the interpreter really does,
through a ``sys.addaudithook`` hook that cannot be removed once installed:

* no writes of any kind (files, directories, deletes, renames, registry, temp files);
* reads and directory listings only under the Python installation, the project's ``plugins/`` package and the
  plugin's own folder - the rest of the disk (keys, configs, user files) is off limits;
* no process creation, ``ctypes``, ``webbrowser``;
* sockets may only connect to *global* IP addresses: loopback, private, link-local and similar addresses
  (Chrome's debug port, Ollama, local MCP servers, cloud metadata) are refused after name resolution;
* the plugin's declared ``allowed_hosts`` further limits which names it may resolve and reach (see ``_Egress``).

Every refusal raises ``PermissionError`` so the plugin's error is reported exactly by the loader.
"""
from __future__ import annotations

import ipaddress
import os
import sys
import threading
from pathlib import Path

_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC | getattr(os, "O_EXCL", 0))

_DENIED_EVENTS = frozenset({
    "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork", "os.forkpty", "os.kill",
    "os.killpg", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.lchown", "os.truncate",
    "os.symlink", "os.link", "os.utime", "os.chdir", "os.fchdir", "os.mkfifo", "os.mknod", "os.putenv",
    "os.unsetenv", "os.chroot", "os.setxattr", "os.removexattr", "os.add_dll_directory", "os.setuid", "os.setgid",
    "socket.bind", "socket.sethostname", "_posixsubprocess.fork_exec", "_winapi.CreateProcess",
    "_winapi.CreateFile", "_winapi.CreateJunction", "_winapi.CreateNamedPipe", "_winapi.OpenProcess",
})
_DENIED_PREFIXES = ("shutil.", "subprocess.", "ctypes.", "pty.", "webbrowser.", "tempfile.", "mmap.", "resource.")
_DENIED_IMPORTS = frozenset({"ctypes", "_ctypes", "pty", "webbrowser", "multiprocessing", "subprocess"})
_REGISTRY_WRITES = ("Create", "Set", "Delete", "Save", "Load", "Flush", "Disable", "Enable")

_state = threading.local()


def _real(path) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def _under(path: str, roots: tuple[str, ...]) -> bool:
    return any(path == root or path.startswith(root + os.sep) for root in roots)


def _deny(reason: str) -> None:
    raise PermissionError(f"blocked by the plugin runtime guard: {reason}")


def _is_write(mode, flags) -> bool:
    if isinstance(mode, str) and any(ch in mode for ch in "wax+"):
        return True
    return isinstance(flags, int) and bool(flags & _WRITE_FLAGS)


def _norm_ip(value: str):
    """``value`` as an ``ipaddress`` object (IPv4-mapped IPv6 unwrapped), or None when it is not an IP literal."""
    try:
        ip = ipaddress.ip_address(str(value).split("%", 1)[0])
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


class _Egress:
    """Which hosts a plugin may talk to.

    ``allowed_hosts`` None = legacy plugin (any public address); ``[]`` = no network; ``["*"]`` = any public address;
    otherwise only the listed names (``*.example.com`` matches subdomains). A name is resolved here once it is
    allowed, so the connection that follows is accepted only for those addresses.
    """

    def __init__(self, allowed_hosts) -> None:
        hosts = None if allowed_hosts is None else [str(h).lower() for h in allowed_hosts]
        self.hosts = hosts or []
        self.any_public = hosts is None or "*" in self.hosts
        self.names: set[str] = set()
        self.ips: set = set()

    def _matches(self, host: str) -> bool:
        return any(host == p or (p.startswith("*.") and host.endswith(p[1:]) and host != p[2:]) for p in self.hosts)

    def check_name(self, host) -> None:
        if self.any_public:
            return
        name = os.fsdecode(host).lower().rstrip(".") if host not in (None, "") else ""
        if not name or not self._matches(name):
            _deny(f"host '{name or host}' is not in the plugin's allowed_hosts")
        self.names.add(name)

    def _resolve_allowed(self) -> None:
        import socket

        for name in list(self.names):
            try:
                for info in socket.getaddrinfo(name, None):
                    ip = _norm_ip(info[4][0])
                    if ip is not None:
                        self.ips.add(ip)
            except OSError:
                continue

    def check_connect(self, address) -> None:
        if not (isinstance(address, tuple) and address and isinstance(address[0], str)):
            _deny("only network sockets are allowed")
        ip = _norm_ip(address[0])
        if ip is None:
            _deny(f"connection to unresolved host '{address[0]}'")
        if not ip.is_global:
            _deny(f"connection to non-public address {ip}")
        if self.any_public:
            return
        if ip not in self.ips and not self._matches(str(ip)):
            self._resolve_allowed()
            if ip not in self.ips:
                _deny(f"connection to {ip}, which is not an allowed host")


def install(project_root: str | Path, plugin_file: str | Path, allowed_hosts=None) -> None:
    """Arm the audit hook. ``project_root``/``plugin_file`` define the readable roots; ``allowed_hosts`` the network."""
    import socket  # noqa: F401 - loaded before the hook so the hook never has to import anything

    egress = _Egress(allowed_hosts)
    sys.dont_write_bytecode = True  # imports must not write .pyc files
    prefixes = {sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "base_exec_prefix", sys.prefix)}
    roots = tuple(sorted({
        *(_real(p) for p in prefixes),
        _real(Path(project_root) / "plugins"),
        _real(Path(plugin_file).parent),
    }))
    # Entries the import system lists to find packages (the project root itself, never its other contents).
    import_dirs = frozenset(_real(p) for p in sys.path if p and os.path.isdir(p))

    def hook(event: str, args: tuple) -> None:
        if getattr(_state, "busy", False):
            return
        _state.busy = True
        try:
            _check(event, args)
        finally:
            _state.busy = False

    def _check(event: str, args: tuple) -> None:
        if event == "open":
            path, mode, flags = (args + (None, None, None))[:3]
            if isinstance(path, int):
                return
            if _is_write(mode, flags):
                _deny(f"write access to {path!s}")
            if not _under(_real(path), roots):
                _deny(f"reading {path!s} (outside the plugin's roots)")
        elif event in ("os.listdir", "os.scandir"):
            path = args[0] if args else None
            if path is None or isinstance(path, int):
                path = os.getcwd()
            resolved = _real(path)
            if not (_under(resolved, roots) or resolved in import_dirs):
                _deny(f"listing {path!s} (outside the plugin's roots)")
        elif event in ("socket.connect", "socket.sendto"):
            egress.check_connect(args[1] if len(args) > 1 else None)
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex"):
            egress.check_name(args[0] if args else None)
        elif event in ("socket.gethostbyaddr", "socket.getnameinfo"):
            if not egress.any_public:
                _deny("reverse DNS lookups are not allowed")
        elif event == "import":
            if args and str(args[0]).split(".", 1)[0] in _DENIED_IMPORTS:
                _deny(f"import of {args[0]}")
        elif event.startswith("winreg."):
            if event.split(".", 1)[1].startswith(_REGISTRY_WRITES):
                _deny(f"registry write {event}")
        elif event in _DENIED_EVENTS or event.startswith(_DENIED_PREFIXES):
            _deny(event)

    sys.addaudithook(hook)
