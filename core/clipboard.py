"""Clipboard helpers shared by terminal and browser computer-use actions."""

from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from typing import Any, Protocol

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_CLIPBOARD_LOCK = threading.Lock()


class ClipboardBackend(Protocol):
    def get(self) -> str: ...
    def set(self, text: str) -> None: ...


class _InProcessClipboard:
    """In-process clipboard backend using Win32 APIs / win32clipboard / pyperclip."""

    def get(self) -> str:
        if os.name == "nt":
            try:
                import win32clipboard  # type: ignore

                with _CLIPBOARD_LOCK:
                    win32clipboard.OpenClipboard()
                    try:
                        if win32clipboard.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                            data = win32clipboard.GetClipboardData(_CF_UNICODETEXT)
                            return str(data) if data is not None else ""
                        return ""
                    finally:
                        win32clipboard.CloseClipboard()
            except ImportError:
                return self._win32_ctypes_get()
            except Exception as exc:
                raise RuntimeError(f"Win32 clipboard read failed: {exc}") from exc

        try:
            import pyperclip  # type: ignore

            return str(pyperclip.paste() or "")
        except Exception as exc:
            raise RuntimeError(f"System clipboard access failed: {exc}") from exc

    def set(self, text: str) -> None:
        if os.name == "nt":
            try:
                import win32clipboard  # type: ignore

                with _CLIPBOARD_LOCK:
                    win32clipboard.OpenClipboard()
                    try:
                        win32clipboard.EmptyClipboard()
                        win32clipboard.SetClipboardData(_CF_UNICODETEXT, text)
                    finally:
                        win32clipboard.CloseClipboard()
                return
            except ImportError:
                self._win32_ctypes_set(text)
                return
            except Exception as exc:
                raise RuntimeError(f"Win32 clipboard write failed: {exc}") from exc

        try:
            import pyperclip  # type: ignore

            pyperclip.copy(text)
        except Exception as exc:
            raise RuntimeError(f"System clipboard access failed: {exc}") from exc

    @staticmethod
    def _win32_ctypes_get() -> str:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.GetClipboardData.restype = ctypes.c_void_p

        with _CLIPBOARD_LOCK:
            if not user32.OpenClipboard(None):
                raise RuntimeError("Could not open Windows clipboard.")
            try:
                if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                    return ""
                handle = user32.GetClipboardData(_CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()

    @staticmethod
    def _win32_ctypes_set(text: str) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        buffer = ctypes.create_unicode_buffer(text)
        byte_len = ctypes.sizeof(buffer)
        with _CLIPBOARD_LOCK:
            if not user32.OpenClipboard(None):
                raise RuntimeError("Could not open Windows clipboard.")
            h_mem = kernel32.GlobalAlloc(_GMEM_MOVEABLE, byte_len)
            if not h_mem:
                user32.CloseClipboard()
                raise RuntimeError("Could not allocate clipboard buffer.")
            transferred = False
            try:
                ptr = kernel32.GlobalLock(h_mem)
                if not ptr:
                    raise RuntimeError("Could not lock clipboard buffer.")
                try:
                    ctypes.memmove(ptr, buffer, byte_len)
                finally:
                    kernel32.GlobalUnlock(h_mem)
                user32.EmptyClipboard()
                if not user32.SetClipboardData(_CF_UNICODETEXT, h_mem):
                    raise RuntimeError("SetClipboardData failed.")
                transferred = True
            finally:
                if not transferred:
                    kernel32.GlobalFree(h_mem)
                user32.CloseClipboard()


_backend: ClipboardBackend = _InProcessClipboard()


def set_backend(backend: ClipboardBackend) -> ClipboardBackend:
    """Replace the system backend and return the previous one (primarily for tests)."""
    global _backend
    previous, _backend = _backend, backend
    return previous


def get() -> str:
    return _backend.get()


def set(text: str) -> None:
    if not isinstance(text, str):
        raise TypeError("Clipboard content must be text.")
    _backend.set(text)


def copy_selection(browser: Any = None) -> str:
    if browser is None:
        return get()
    copy = getattr(browser, "copy_selection", None)
    if not callable(copy):
        raise TypeError("browser must provide copy_selection().")
    text = copy()
    if not isinstance(text, str):
        raise TypeError("Browser selection must be text.")
    set(text)
    return text


def paste_into(
    target: str | Callable[[str], None] | Any,
    *,
    browser: Any = None,
) -> None:
    text = get()
    if browser is not None:
        paste = getattr(browser, "paste_text", None)
        if not callable(paste) or not isinstance(target, str):
            raise TypeError("Browser paste requires a selector and paste_text().")
        paste(target, text)
        return
    if callable(target):
        target(text)
        return
    type_text = getattr(target, "type_text", None)
    if callable(type_text):
        type_text(text)
        return
    raise TypeError("Terminal paste target must be callable or provide type_text().")
