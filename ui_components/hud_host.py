"""Embedded Qt WebEngine HUD, viewer 3D, and safe integrated browser host helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import webbrowser
from collections.abc import Mapping
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.browser_interaction import build_click_link_script, build_keyboard_event_script
from core.browser_url import is_allowed_http_scheme, normalize_http_url
from core.page_reader import build_page_read_script
from ui_components.theme import C

_REPO_ROOT = Path(__file__).resolve().parent.parent


def open_chat_link(url: QUrl) -> None:
    """Open an explicitly clicked HTTP(S) chat link in the system browser."""
    try:
        if not is_allowed_http_scheme(url.scheme()):
            raise ValueError("Only HTTP(S) links are allowed")
        normalized = normalize_http_url(url.toString())
        if not QDesktopServices.openUrl(QUrl(normalized)):
            raise RuntimeError("The system browser could not open the link")
    except (TypeError, ValueError, RuntimeError) as exc:
        logging.getLogger(__name__).warning("Could not open chat link: %s", exc)


def use_html_hud(environ: dict[str, str] | None = None) -> bool:
    """Return True only when legacy/HTML HUD is explicitly enabled via JARVIS_HTML_HUD=1."""
    values = os.environ if environ is None else environ
    raw = str(values.get("JARVIS_HTML_HUD", "0") or "").strip().casefold()
    return raw in {"1", "true", "yes", "on"}


def use_hybrid_html_center(environ: Mapping[str, str] | None = None) -> bool:
    """Return True when the HUD should use the HTML5 center inside PyQt6 native chrome.

    Enabled by default on desktop runs unless ``JARVIS_HYBRID_CENTER`` disables it.
    Under ``QT_QPA_PLATFORM=offscreen`` it defaults to False unless explicitly opted in
    so headless test runs do not spawn Chromium subprocesses unnecessarily.
    """
    values = os.environ if environ is None else environ
    raw = str(values.get("JARVIS_HYBRID_CENTER", "") or "").strip().casefold()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    platform = str(values.get("QT_QPA_PLATFORM", "") or "").strip().casefold()
    return platform != "offscreen"


class _GEVWebEnginePage(QWebEnginePage):
    def __init__(self, parent, message_handler):
        super().__init__(parent)
        self._message_handler = message_handler

    def javaScriptConsoleMessage(self, level, message, line_number, source_id):
        prefix = "GEV_MSG:"
        if message and message.startswith(prefix):
            try:
                payload = json.loads(message[len(prefix) :])
            except json.JSONDecodeError as exc:
                print(f"[GEV] Messaggio JavaScript non valido: {exc}", flush=True)
                return
            if isinstance(payload, dict):
                self._message_handler(payload)
            return
        super().javaScriptConsoleMessage(level, message, line_number, source_id)


class _ViewerPage(QWebEnginePage):
    """Viewer page: navigation is limited to the local assets/viewer3d folder."""

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        from core.viewer3d import is_viewer_url_allowed

        if not is_viewer_url_allowed(url.toString(), _REPO_ROOT / "assets" / "viewer3d"):
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class ViewerBridge(QObject):
    """QWebChannel object exposed to viewer.js as `bridge` (hover and 3D events)."""

    hoverChanged = pyqtSignal(str, str)
    viewerEvent = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)

    @pyqtSlot(str, str)
    def onEvent(self, name: str, payload_json: str) -> None:
        from core.viewer3d import parse_event

        event = parse_event(name, payload_json)
        if event is not None:
            self.viewerEvent.emit(*event)

    @pyqtSlot(str, str)
    def onHover(self, name: str, text: str) -> None:
        from core.viewer3d import sanitize_hover

        hover = sanitize_hover(name, text)
        if hover is not None:
            self.hoverChanged.emit(hover["name"], hover["text"])


class _SafeBrowserPage(QWebEnginePage):
    def __init__(self, parent, blocked_callback):
        super().__init__(parent)
        self._blocked_callback = blocked_callback

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if not is_allowed_http_scheme(url.scheme()):
            self._blocked_callback()
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class _HudBrowserPage(QWebEnginePage):
    def __init__(self, parent=None):
        super().__init__(parent)
        _configure_iris_page(self)

    @staticmethod
    def navigation_allowed(url, is_main_frame: bool) -> bool:
        if is_main_frame:
            return url.scheme() == "http" and url.host() in ("127.0.0.1", "localhost")
        return (
            url.scheme() == "https"
            and url.host() == "mira-humanoid.vercel.app"
            and url.port(-1) in (-1, 443)
        )

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if is_main_frame and navigation_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            open_chat_link(url)
            return False
        if not self.navigation_allowed(url, is_main_frame):
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


_IRIS_AUTO_ENTRY_SCRIPT = """
(() => {
  if (location.origin !== "https://mira-humanoid.vercel.app") return;
  let attempts = 0;
  const timer = setInterval(() => {
    const enter = [...document.querySelectorAll("button")]
      .find(button => button.textContent.trim() === "ENTER");
    if (enter) {
      clearInterval(timer);
      enter.click();
    } else if (++attempts >= 120) {
      clearInterval(timer);
    }
  }, 250);
})();
"""


def _configure_iris_page(page) -> None:
    page.settings().setAttribute(
        QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
    )
    script = QWebEngineScript()
    script.setName("jarvis-iris-direct-entry")
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(True)
    script.setSourceCode(_IRIS_AUTO_ENTRY_SCRIPT)
    page.scripts().insert(script)


def load_hud_browser(window, url: str) -> None:
    target = QUrl(url)
    if (
        not target.isValid()
        or target.scheme() != "http"
        or target.host() not in ("127.0.0.1", "localhost")
        or not 1 <= target.port(-1) <= 65535
    ):
        window._log_sig.emit("SYS: HUD browser URL must use the local Jarvis bridge.")
        return
    window._hud_browser_url = url
    window._hud_browser_requested = True
    window._hud_browser_view.load(target)


def on_hud_browser_load_finished(window, succeeded: bool) -> None:
    if not window._hud_browser_requested:
        return
    window._hud_browser_loaded = bool(succeeded)
    window._hud_cam_stack.setCurrentWidget(window._hud_browser_view)
    window._main_content_stack.setCurrentWidget(window._browser_split)
    window._header_panel.hide()
    window._content_panel.hide()
    window._footer_panel.hide()
    if succeeded:
        window._hud_render_retries = 0
        for attr in ("_hud_reload_timer", "_clock_tmr"):
            timer = getattr(window, attr, None)
            if timer is not None and hasattr(timer, "stop"):
                timer.stop()
    window.setWindowTitle("JARVIS VII · IRIS")
    window._center_split.setSizes([window._center_split.height(), 0])
    if not succeeded:
        print(
            "[HUD] Embedded HUD failed to load; native HUD fallback is disabled.",
            flush=True,
        )
        window._log_sig.emit(
            "ERR: Embedded HUD failed to load; the legacy HUD remains disabled."
        )


def on_hud_render_process_terminated(window, status, exit_code: int) -> bool:
    """Auto-recover the embedded HUD Chromium renderer up to 3 times on crash."""
    if status == QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
        return False
    retries = getattr(window, "_hud_render_retries", 0) + 1
    window._hud_render_retries = retries
    url = getattr(window, "_hud_browser_url", None)
    if retries <= 3 and url:
        window._log_sig.emit(
            f"WARN: HUD WebEngine renderer terminated (status={status}, code={exit_code}); "
            f"reloading ({retries}/3)..."
        )
        load_hud_browser(window, url)
        return True
    window._log_sig.emit(
        f"ERR: HUD WebEngine renderer terminated repeatedly (status={status}, code={exit_code}); "
        "automatic reload halted."
    )
    return False


def build_browser_panel(window, *, on_show_gemini_chat) -> QWidget:
    panel = QWidget()
    panel.setObjectName("IntegratedBrowser")
    panel.setStyleSheet(f"""
        QWidget#IntegratedBrowser {{ background: {C.DARK}; }}
        QLineEdit {{
            background: #000d12; color: {C.TEXT};
            border: 1px solid {C.BORDER}; border-radius: 3px; padding: 5px 8px;
        }}
        QPushButton {{
            background: {C.PANEL}; color: {C.PRI};
            border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px;
        }}
        QPushButton:hover {{ border-color: {C.PRI}; }}
    """)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.setSpacing(6)

    toolbar = QHBoxLayout()
    toolbar.setSpacing(5)
    window._browser_back_button = QPushButton("←")
    window._browser_back_button.setToolTip("Back")
    window._browser_back_button.clicked.connect(window._browser_go_back)
    toolbar.addWidget(window._browser_back_button)

    window._browser_forward_button = QPushButton("→")
    window._browser_forward_button.setToolTip("Forward")
    window._browser_forward_button.clicked.connect(window._browser_go_forward)
    toolbar.addWidget(window._browser_forward_button)

    reload_button = QPushButton("⟳")
    reload_button.setToolTip("Reload")
    toolbar.addWidget(reload_button)

    window._browser_address = QLineEdit()
    window._browser_address.setPlaceholderText("https://example.com")
    window._browser_address.returnPressed.connect(window._navigate_browser_address)
    toolbar.addWidget(window._browser_address, stretch=1)

    window._browser_external_button = QToolButton()
    window._browser_external_button.setText("↗")
    window._browser_external_button.setToolTip("Apri nel browser esterno")
    window._browser_external_button.setAccessibleName("Apri nel browser esterno")
    window._browser_external_button.setFixedSize(32, 32)
    window._browser_external_button.setStyleSheet(
        f"QToolButton {{ background: {C.PANEL}; color: {C.PRI}; "
        f"border: 1px solid {C.BORDER}; border-radius: 16px; "
        f"font-size: 16px; padding: 0; }}"
        f"QToolButton:hover {{ border-color: {C.PRI}; }}"
    )
    window._browser_external_button.clicked.connect(
        window._open_current_browser_externally
    )
    toolbar.addWidget(window._browser_external_button)

    close_button = QPushButton("CLOSE")
    close_button.clicked.connect(window.close_browser)
    toolbar.addWidget(close_button)
    gemini_button = QPushButton("GEMINI CHAT")
    gemini_button.setToolTip("Open Gemini chat inside JARVIS")
    gemini_button.clicked.connect(on_show_gemini_chat)
    toolbar.addWidget(gemini_button)
    layout.addLayout(toolbar)

    window._browser_status = QLabel("Ready")
    window._browser_status.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
    layout.addWidget(window._browser_status)

    window._browser_view = QWebEngineView()
    window._browser_page = _SafeBrowserPage(
        window._browser_view, window._on_browser_navigation_blocked
    )
    window._browser_view.setPage(window._browser_page)
    reload_button.clicked.connect(window._browser_view.reload)
    window._browser_view.urlChanged.connect(window._sync_browser_address)
    window._browser_view.loadStarted.connect(
        lambda: window._browser_status.setText("Loading…")
    )
    window._browser_view.loadFinished.connect(window._on_browser_load_finished)
    window._browser_view.urlChanged.connect(window._update_browser_navigation)
    layout.addWidget(window._browser_view, stretch=1)
    window._update_browser_navigation()
    return panel


def navigate_browser_address(window) -> None:
    try:
        window._open_url_in_webview(window._browser_address.text())
    except (TypeError, ValueError) as exc:
        window._browser_status.setText(f"Invalid URL: {exc}")
        window._log_sig.emit(f"Browser: URL rifiutato: {exc}")


def open_current_browser_externally(window, webbrowser_mod=webbrowser) -> bool:
    try:
        current_url = window._browser_view.url().toString()
        normalized_url = normalize_http_url(current_url)
        print(f"[Browser] Apertura esterna richiesta: {normalized_url}", flush=True)
        window._log_sig.emit(f"Browser esterno: apertura richiesta per {normalized_url}")
        opened = webbrowser_mod.open(normalized_url, new=2)
        if not opened:
            opened = QDesktopServices.openUrl(QUrl(normalized_url))
            print(
                f"[Browser] Esito fallback QDesktopServices: {opened!r} ({normalized_url})",
                flush=True,
            )
    except Exception as exc:
        message = f"Browser esterno: apertura non riuscita: {type(exc).__name__}: {exc}"
        window._browser_status.setText(message)
        window._log_sig.emit(message)
        return False

    print(
        f"[Browser] Esito apertura esterna: {opened!r} ({normalized_url})",
        flush=True,
    )
    if not opened:
        message = (
            "Browser esterno: webbrowser e il servizio desktop "
            "non sono riusciti ad aprire l'URL corrente."
        )
        window._browser_status.setText(message)
        window._log_sig.emit(message)
        return False

    window._browser_status.setText("URL aperto nel browser esterno.")
    return True


def open_url_in_webview(window, url: str) -> None:
    normalized_url = normalize_http_url(url)
    if window._main_content_stack.currentWidget() is not window._browser_split:
        window._browser_return_widget = window._main_content_stack.currentWidget()
    window._main_content_stack.setCurrentWidget(window._browser_split)
    if not window._browser_is_open:
        window._browser_is_open = True
        window._browser_panel.show()
        total_width = max(window._browser_split.width(), 2)
        hud_width = round(total_width * 0.55)
        window._browser_split.setSizes([hud_width, total_width - hud_width])
    window._browser_address.setText(normalized_url)
    window._browser_view.setUrl(QUrl(normalized_url))
    window._browser_status.setText("Loading…")
    window._update_browser_navigation()


def open_task_browser(
    window,
    task_id: str,
    url: str,
    request: tuple[asyncio.AbstractEventLoop, asyncio.Future[str]],
) -> None:
    loop, future = request
    window._task_browser_futures[task_id] = (loop, future)
    try:
        normalized_url = normalize_http_url(url)
        if task_id in window._task_browser_active:
            raise RuntimeError(f"Task {task_id} already has an active browser")
        dialog = window._task_browser_dialog
        if dialog is None:
            dialog = QDialog(window)
            dialog.setWindowTitle("JARVIS Task Browsers")
            dialog.resize(1000, 700)
            layout = QVBoxLayout(dialog)
            window._task_browser_tabs = QTabWidget(dialog)
            layout.addWidget(window._task_browser_tabs)
            window._task_browser_dialog = dialog
        tabs = window._task_browser_tabs
        if tabs is None:
            raise RuntimeError("Task browser tabs are unavailable")

        view = next(
            (
                candidate
                for candidate in window._task_browser_views
                if candidate not in window._task_browser_view_tasks
            ),
            None,
        )
        if view is None:
            view = QWebEngineView()
            view.setPage(
                _SafeBrowserPage(
                    view,
                    lambda: window._log_sig.emit(
                        "Task browser: navigazione non HTTP(S) bloccata"
                    ),
                )
            )
            view.loadFinished.connect(
                lambda succeeded, current_view=view: window._on_task_browser_load_finished(
                    current_view, succeeded
                )
            )
            window._task_browser_views.append(view)
            tabs.addTab(view, "Task")

        window._task_browser_active[task_id] = view
        window._task_browser_view_tasks[view] = task_id
        tabs.setTabText(tabs.indexOf(view), task_id[:8])
        tabs.setCurrentWidget(view)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        view.setUrl(QUrl(normalized_url))
    except Exception as exc:
        window._finish_task_browser(task_id, error=exc)


def on_task_browser_load_finished(window, view: QWebEngineView, succeeded: bool) -> None:
    task_id = window._task_browser_view_tasks.get(view)
    if task_id is None:
        return
    if not succeeded:
        window._finish_task_browser(
            task_id, error=RuntimeError("Embedded browser page load failed")
        )
        return
    view.page().toPlainText(lambda text: window._finish_task_browser(task_id, text=text))


def finish_task_browser(
    window,
    task_id: str,
    *,
    text: object = None,
    error: BaseException | None = None,
    cancelled: bool = False,
) -> None:
    view = window._task_browser_active.pop(task_id, None)
    if view is not None:
        window._task_browser_view_tasks.pop(view, None)
    request = window._task_browser_futures.pop(task_id, None)
    if request is None:
        return
    loop, future = request
    if not isinstance(text, str) and error is None and not cancelled:
        error = RuntimeError("Embedded browser returned invalid page text")
    result_text = text if isinstance(text, str) else ""

    def resolve() -> None:
        if future.done():
            return
        if cancelled:
            future.cancel()
        elif error is not None:
            future.set_exception(error)
        else:
            future.set_result(result_text[:20_000])

    try:
        loop.call_soon_threadsafe(resolve)
    except RuntimeError as exc:
        window._log_sig.emit(f"Task browser: risposta al worker non riuscita: {exc}")


def cancel_task_browser(window, task_id: str) -> None:
    view = window._task_browser_active.get(task_id)
    if view is not None:
        view.stop()
    window._finish_task_browser(task_id, cancelled=True)


def browser_panel_is_active(window) -> bool:
    return (
        window._browser_is_open
        and window._main_content_stack.currentWidget() is window._browser_split
    )


def sync_browser_address(window, url: QUrl) -> None:
    if not window._browser_address.hasFocus():
        window._browser_address.setText(url.toString())


def on_browser_load_finished(window, succeeded: bool) -> None:
    if succeeded:
        host = window._browser_view.url().host()
        window._browser_status.setText(f"Loaded {host}")
        window._log_sig.emit(f"Browser: pagina caricata ({host})")
    else:
        window._browser_status.setText("Page load failed")
        window._log_sig.emit("Browser: caricamento pagina non riuscito")
    window._update_browser_navigation()


def on_browser_navigation_blocked(window) -> None:
    window._browser_status.setText("Blocked non-HTTP(S) navigation")
    window._log_sig.emit("Browser: navigazione non HTTP(S) bloccata")


def press_key_in_webview(window, key: str) -> None:
    if not window._browser_panel_is_active():
        window._log_sig.emit("Browser: impossibile premere un tasto, pagina non attiva")
        return
    window._browser_view.setFocus()
    try:
        script = build_keyboard_event_script(key)
        window._browser_page.runJavaScript(
            script,
            lambda dispatched: window._browser_key_dispatch_finished(key, dispatched),
        )
    except (TypeError, ValueError, RuntimeError) as exc:
        window._log_sig.emit(f"Browser: dispatch tasto non riuscito: {exc}")
        window._browser_native_key_fallback(key)


def browser_key_dispatch_finished(window, key: str, dispatched: object) -> None:
    if dispatched is True:
        window._log_sig.emit(f"Browser: KeyboardEvent {key} dispatch completato")
        return
    window._log_sig.emit(
        f"Browser: dispatch JavaScript {key} non riuscito; uso fallback Qt"
    )
    window._browser_native_key_fallback(key)


def browser_native_key_fallback(window, key: str, qtest_mod) -> None:
    qt_keys = {
        "ArrowUp": Qt.Key.Key_Up,
        "ArrowDown": Qt.Key.Key_Down,
        "ArrowLeft": Qt.Key.Key_Left,
        "ArrowRight": Qt.Key.Key_Right,
        " ": Qt.Key.Key_Space,
        "Enter": Qt.Key.Key_Return,
        "Escape": Qt.Key.Key_Escape,
    }
    qt_key = qt_keys.get(key)
    if qt_key is None and len(key) == 1 and key.isascii() and key.isalpha():
        qt_key = Qt.Key(ord(key.upper()))
    if qt_key is None:
        window._log_sig.emit(f"Browser: fallback Qt non disponibile per {key}")
        return
    window._browser_view.setFocus()
    qtest_mod.keyClick(window._browser_view, qt_key)
    window._log_sig.emit(f"Browser: fallback Qt eseguito per {key}")


def click_link_in_webview(window, link_text: str) -> None:
    if not window._browser_panel_is_active():
        window._log_sig.emit("Browser: impossibile cliccare, pagina non attiva")
        return
    try:
        script = build_click_link_script(link_text)
        window._browser_page.runJavaScript(script, window._browser_link_click_finished)
    except (TypeError, ValueError, RuntimeError) as exc:
        window._log_sig.emit(f"Browser: click link non riuscito: {exc}")


def browser_link_click_finished(window, result: object) -> None:
    if not isinstance(result, dict):
        window._log_sig.emit("Browser: la pagina non ha restituito l'esito del click")
        return
    if result.get("ok") is True:
        window._log_sig.emit("Browser: link cliccato")
    elif result.get("reason") == "ambiguous":
        window._log_sig.emit("Browser: testo link ambiguo; nessun link cliccato")
    else:
        window._log_sig.emit("Browser: link visibile non trovato")


def read_page_aloud(window, mode: str = "page") -> None:
    if not window._browser_panel_is_active():
        window._log_sig.emit("Screen reader: aprire prima una pagina nel browser Jarvis")
        return
    if window._page_read_pending or window._page_reader.is_running:
        window._log_sig.emit("Screen reader: una lettura è già in corso")
        return
    try:
        script = build_page_read_script(mode)
    except ValueError as exc:
        window._log_sig.emit(f"Screen reader: {exc}")
        return
    window._page_read_pending = True
    window._page_read_mode = mode
    window._page_reader_audio_sig.emit(True)
    try:
        window._browser_page.runJavaScript(script, window._on_browser_page_text)
    except RuntimeError as exc:
        window._page_read_pending = False
        window._page_reader_audio_sig.emit(False)
        window._log_sig.emit(f"Screen reader: estrazione DOM non riuscita: {exc}")


def on_browser_page_text(window, page_text: object) -> None:
    if not window._page_read_pending:
        return
    window._page_read_pending = False
    if not isinstance(page_text, str):
        window._page_reader_audio_sig.emit(False)
        window._browser_status.setText("Page text unavailable")
        window._log_sig.emit("Screen reader: estrazione del testo pagina non riuscita")
        return
    try:
        plan = window._page_reader.start(page_text)
    except (TypeError, ValueError, RuntimeError) as exc:
        window._page_reader_audio_sig.emit(False)
        window._browser_status.setText("Page reading unavailable")
        window._log_sig.emit(f"Screen reader: {exc}")
        return
    suffix = "; testo limitato" if plan.truncated else ""
    mode = getattr(window, "_page_read_mode", "page")
    window._browser_status.setText(f"Reading {mode} ({len(plan.chunks)} chunks)")
    window._log_sig.emit(
        f"Screen reader: lettura {mode} avviata in {len(plan.chunks)} chunk{suffix}"
    )
