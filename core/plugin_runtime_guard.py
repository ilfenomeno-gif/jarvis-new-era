"""Runtime guard for auto-generated plugins (installed inside the sandbox worker, never in the assistant).

The AST guard (``core.plugin_guard``) is a static filter and can be sidestepped through any re-exported module on
an allowed one (``urllib.request.os``...). This guard enforces the same policy on what the interpreter really does,
through a ``sys.addaudithook`` hook that cannot be removed once installed:

* no writes of any kind (files, directories, deletes, renames, registry, temp files);
* reads and directory listings only under the Python installation, the project's ``plugins/`` package and the
  plugin's own folder - the rest of the disk (keys, configs, user files) is off limits;
* no process creation, ``ctypes``, ``webbrowser``;
* sockets may only connect to *global* IP addresses: loopback, private, link-local and similar addresses
  (Chrome's debug port, Ollama, local MCP servers, cloud metadata) are refused after name resolution.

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


def _check_address(address) -> None:
    if not (isinstance(address, tuple) and address and isinstance(address[0], str)):
        _deny("only network sockets are allowed")
    host = address[0].split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        _deny(f"connection to unresolved host '{host}'")
        return
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if not ip.is_global:
        _deny(f"connection to non-public address {ip}")


def install(project_root: str | Path, plugin_file: str | Path) -> None:
    """Arm the audit hook. ``project_root``/``plugin_file`` define the readable roots."""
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
            _check_address(args[1] if len(args) > 1 else None)
        elif event == "import":
            if args and str(args[0]).split(".", 1)[0] in _DENIED_IMPORTS:
                _deny(f"import of {args[0]}")
        elif event.startswith("winreg."):
            if event.split(".", 1)[1].startswith(_REGISTRY_WRITES):
                _deny(f"registry write {event}")
        elif event in _DENIED_EVENTS or event.startswith(_DENIED_PREFIXES):
            _deny(event)

    sys.addaudithook(hook)
