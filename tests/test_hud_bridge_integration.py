from __future__ import annotations

import asyncio
import json
import socket
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import main
from PyQt6.QtCore import QUrl, QUrlQuery
from PyQt6.QtWidgets import QMessageBox
from core.hud_bridge import HudBridge
from ui import JarvisUI, MainWindow, _HudBrowserPage


class _Hud:
    def __init__(self):
        self.chat = []
        self.plugins = []
        self.speaking = []

    def push_chat(self, role, text):
        self.chat.append((role, text))

    def set_plugins(self, plugins):
        self.plugins = list(plugins)

    def set_speaking(self, on, level=None):
        self.speaking.append((on, level))


def test_hud_bridge_starts_and_dispatches_settings_before_live_runtime():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    calls = []
    received = threading.Event()
    gev_opened = threading.Event()
    logs = []

    def open_gev():
        calls.append("open_gev")
        gev_opened.set()

    ui = SimpleNamespace(
        system_action=lambda action: (calls.append(action), received.set()),
        open_gev_tab_direct=open_gev,
        confirm_hud_pair=lambda response: None,
        show_hud_browser=lambda url: calls.append(url),
        write_log=logs.append,
    )
    bridge = HudBridge(port=port)

    try:
        main._start_hud_bridge(ui, bridge)
        assert calls[0].startswith(bridge.url)
        assert f"token={bridge._access_token}" in calls[0]
        assert bridge._server is not None
        assert logs == [
            "SYS: HUD caricata dal file HTML locale e collegata al runtime."
        ]

        payload = json.dumps({"action": "fullscreen"}).encode()
        request = Request(
            bridge.url + "api/system?token=" + bridge._access_token,
            data=payload,
            headers={"Content-Type": "application/json", "X-HUD": "1"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            assert response.status == 204
        assert received.wait(2)
        assert calls[1] == "fullscreen"

        gev_request = Request(
            bridge.url + "api/gev/open?token=" + bridge._access_token,
            data=b"{}",
            headers={"Content-Type": "application/json", "X-HUD": "1"},
            method="POST",
        )
        with urlopen(gev_request, timeout=2) as response:
            assert response.status == 204
        assert gev_opened.wait(2)
        assert calls[2] == "open_gev"
    finally:
        bridge.stop()


def test_hud_bridge_rejects_gev_open_without_runtime_callback():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    bridge = HudBridge(port=port)
    bridge.start(window="none")
    try:
        request = Request(
            bridge.url + "api/gev/open?token=" + bridge._access_token,
            data=b"{}",
            headers={"Content-Type": "application/json", "X-HUD": "1"},
            method="POST",
        )
        with pytest.raises(HTTPError) as error:
            urlopen(request, timeout=2)
        assert error.value.code == 503
    finally:
        bridge.stop()


def test_gev_entry_dispatches_on_ui_signal_and_falls_back_to_direct_open():
    scripts = []
    messages = []

    class _Signal:
        def emit(self, *args):
            if len(args) == 2:
                scripts.append(args[0])
                args[1](False)
            else:
                messages.append(json.loads(args[0]))

    ui = object.__new__(JarvisUI)
    ui._win = SimpleNamespace(
        _hud_browser_js_sig=_Signal(),
        _gev_send_sig=_Signal(),
    )
    ui.open_gev_with_transition()

    assert "jarvisHudEnterGev" in scripts[0]
    assert messages == [{"action": "open_tab", "params": {}}]


def _live_with_fake_session(monkeypatch):
    sent = []

    class _Session:
        async def send_client_content(self, **payload):
            sent.append(payload)

    jarvis = object.__new__(main.JarvisLive)
    jarvis._hud = _Hud()
    jarvis._loop = object()
    jarvis.session = _Session()
    jarvis._brain_router = SimpleNamespace(backend="gemini")
    jarvis._observe_pattern_feedback = lambda _text: None
    jarvis._schedule_geo_route = lambda _text: None
    jarvis._prompt_router = SimpleNamespace(
        instruction_for=lambda _text: "istruzione dinamica"
    )
    monkeypatch.setattr(main.pattern_learner, "get_hints_for", lambda _text: "")
    monkeypatch.setattr(
        main.asyncio,
        "run_coroutine_threadsafe",
        lambda coroutine, _loop: asyncio.run(coroutine),
    )
    return jarvis, sent


def test_hud_message_uses_live_session_without_echoing_user_message(monkeypatch):
    jarvis, sent = _live_with_fake_session(monkeypatch)

    jarvis._on_hud_message("Ciao Jarvis")

    assert jarvis._hud.chat == []
    assert sent == [
        {
            "turns": {
                "parts": [
                    {"text": "istruzione dinamica"},
                    {"text": "Ciao Jarvis"},
                ]
            },
            "turn_complete": True,
        }
    ]


def test_desktop_text_command_is_mirrored_to_hud(monkeypatch):
    jarvis, _sent = _live_with_fake_session(monkeypatch)

    jarvis._on_text_command("Apri il browser")

    assert jarvis._hud.chat == [("user", "Apri il browser")]


def test_geo_route_dispatches_explicit_destination_to_gev():
    dispatched = threading.Event()
    calls = []
    logs = []
    ui = SimpleNamespace(write_log=logs.append)

    def run_plugin(name, parameters, *, player, session_memory):
        calls.append((name, parameters, player, session_memory))
        dispatched.set()
        return "Apro God's Eye View su Roma."

    jarvis = object.__new__(main.JarvisLive)
    jarvis._plugin_registry = SimpleNamespace(run=run_plugin)
    jarvis.ui = ui

    async def route_request():
        jarvis._loop = asyncio.get_running_loop()
        jarvis._schedule_geo_route("Come stai?")
        jarvis._schedule_geo_route("Portami a Roma")
        assert await asyncio.to_thread(dispatched.wait, 2)

    asyncio.run(route_request())

    assert calls == [
        (
            "gev",
            {
                "action": "open_with_context",
                "location": "Roma",
                "intent": "geo",
                "theme": "",
                "epoch": "",
            },
            ui,
            None,
        )
    ]
    assert logs == ["GEV: Apro God's Eye View su Roma."]


def test_plugin_toggle_persists_state_updates_hud_and_reconnects(monkeypatch):
    enabled = {"calendar": True}
    jarvis = object.__new__(main.JarvisLive)
    jarvis._hud = _Hud()
    jarvis._plugin_registry = SimpleNamespace(
        list_for_ui=lambda: [
            {
                "name": "calendar",
                "valid": True,
                "enabled": enabled["calendar"],
            },
            {"name": "broken", "valid": False, "enabled": False},
        ]
    )
    jarvis.ui = SimpleNamespace(write_log=lambda _message: None)
    jarvis.session = object()
    reconnects = []
    jarvis.request_reconnect = lambda **kwargs: reconnects.append(kwargs)

    def save_plugin_enabled(name, value):
        enabled[name] = value

    monkeypatch.setattr(
        "memory.config_manager.save_plugin_enabled",
        save_plugin_enabled,
    )

    jarvis._on_hud_plugin_toggle("calendar")

    assert enabled["calendar"] is False
    assert jarvis._hud.plugins == [{"name": "calendar", "active": False}]
    assert reconnects == [
        {"keep_context": True, "reason": "HUD plugin calendar disabled"}
    ]


def test_speaking_level_is_forwarded_to_hud():
    jarvis = object.__new__(main.JarvisLive)
    jarvis._hud = _Hud()
    jarvis._speaking_lock = threading.Lock()
    jarvis._is_speaking = False
    jarvis.ui = SimpleNamespace(
        muted=False,
        set_state=lambda _state: None,
    )

    jarvis.set_speaking(True, level=0.65)

    assert jarvis._hud.speaking == [(True, 0.65)]


def test_bridge_serves_authenticated_hud_and_forwards_chat():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    received = []
    received_event = threading.Event()
    humanoid_states = []
    humanoid_event = threading.Event()
    bridge = HudBridge(port=port)
    bridge.on_message = lambda text: (received.append(text), received_event.set())
    bridge.on_humanoid = lambda visible: (
        humanoid_states.append(visible),
        humanoid_event.set(),
    )

    try:
        bridge.start(window="none")
        try:
            urlopen(bridge.url, timeout=2)
        except HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("The bridge served the HUD without a token")

        with urlopen(bridge.local_hud_url, timeout=2) as response:
            assert response.status == 200
            assert response.headers["Content-Type"] == "text/html; charset=utf-8"
            assert b'id="bridgeConnect"' in response.read()

        payload = json.dumps({"text": "  ciao  "}).encode()
        request = Request(
            bridge.url + "api/chat?token=" + bridge._access_token,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-HUD": "1",
            },
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            assert response.status == 204
        assert received_event.wait(2)
        assert received == ["ciao"]

        payload = json.dumps({"visible": True}).encode()
        request = Request(
            bridge.url + "api/humanoid?token=" + bridge._access_token,
            data=payload,
            headers={"Content-Type": "application/json", "X-HUD": "1"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            assert response.status == 204
        assert humanoid_event.wait(2)
        assert humanoid_states == [True]

        invalid_request = Request(
            bridge.url + "api/humanoid?token=" + bridge._access_token,
            data=json.dumps({"visible": 1}).encode(),
            headers={"Content-Type": "application/json", "X-HUD": "1"},
            method="POST",
        )
        try:
            urlopen(invalid_request, timeout=2)
        except HTTPError as exc:
            assert exc.code == 400
        else:
            raise AssertionError("The bridge accepted a non-boolean Iris state")
    finally:
        bridge.stop()


def test_local_html_can_use_authenticated_bridge_and_rejects_missing_token():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    received = []
    received_event = threading.Event()
    bridge = HudBridge(port=port)
    bridge.on_message = lambda text: (received.append(text), received_event.set())

    try:
        bridge.start(window="none")
        query = f"token={bridge._access_token}"
        endpoint = bridge.url + "api/chat?" + query
        preflight = Request(
            endpoint,
            headers={
                "Origin": "null",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-hud",
            },
            method="OPTIONS",
        )
        with urlopen(preflight, timeout=2) as response:
            assert response.status == 204
            assert response.headers["Access-Control-Allow-Origin"] == "null"

        payload = json.dumps({"text": "ciao da file"}).encode()
        request = Request(
            endpoint,
            data=payload,
            headers={
                "Origin": "null",
                "Content-Type": "application/json",
                "X-HUD": "1",
            },
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            assert response.status == 204
            assert response.headers["Access-Control-Allow-Origin"] == "null"
        assert received_event.wait(2)
        assert received == ["ciao da file"]

        received_event.clear()
        same_origin_request = Request(
            bridge.url + "api/chat?token=" + bridge._access_token,
            data=json.dumps({"text": "ciao same-origin"}).encode(),
            headers={
                "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json",
                "X-HUD": "1",
            },
            method="POST",
        )
        with urlopen(same_origin_request, timeout=2) as response:
            assert response.status == 204
        assert received_event.wait(2)
        assert received[-1] == "ciao same-origin"

        unauthorized = Request(
            bridge.url + "api/chat",
            headers={
                "Origin": "null",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-hud",
            },
            method="OPTIONS",
        )
        try:
            urlopen(unauthorized, timeout=2)
        except HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("File-origin preflight without a token was accepted")

        unauthorized_events = Request(
            bridge.url + "events",
            headers={"Origin": "null"},
        )
        try:
            urlopen(unauthorized_events, timeout=2)
        except HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("File-origin events without a token were accepted")

        unauthorized_same_origin_events = Request(
            bridge.url + "events",
            headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        try:
            urlopen(unauthorized_same_origin_events, timeout=2)
        except HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("Same-origin events without a token were accepted")
    finally:
        bridge.stop()


def test_local_html_pairing_requires_desktop_approval():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    bridge = HudBridge(port=port)

    def approve(response):
        response["approved"] = True
        response["event"].set()

    bridge.on_pair_request = approve
    try:
        bridge.start(window="none")
        request = Request(
            bridge.url + "api/pair",
            headers={"Origin": "null"},
        )
        with urlopen(request, timeout=2) as response:
            assert response.status == 200
            assert response.headers["Access-Control-Allow-Origin"] == "null"
            assert json.loads(response.read()) == {"token": bridge._access_token}

        originless = Request(bridge.url + "api/pair")
        with urlopen(originless, timeout=2) as response:
            assert response.status == 200
            assert response.headers["Access-Control-Allow-Origin"] == "null"
            assert json.loads(response.read()) == {"token": bridge._access_token}

        rejected = Request(
            bridge.url + "api/pair",
            headers={"Origin": "https://example.com"},
        )
        try:
            urlopen(rejected, timeout=2)
        except HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("A web origin was allowed to request local pairing")
    finally:
        bridge.stop()


def test_desktop_pair_dialog_sets_approval_and_releases_waiter(monkeypatch):
    response = {"event": threading.Event(), "approved": False}
    monkeypatch.setattr(
        "ui.QMessageBox.question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )

    MainWindow._confirm_hud_pair_request(object(), response)

    assert response["approved"] is True
    assert response["event"].is_set()


def test_hud_browser_allows_local_file_and_bridge_main_page_and_mira_iframe():
    allow = _HudBrowserPage.navigation_allowed
    assert not allow(QUrl("http://127.0.0.1:8765/"), True)
    assert not allow(QUrl("http://localhost:8765/"), True)
    assert allow(QUrl("http://127.0.0.1:8765/?token=valid"), True)
    assert allow(QUrl("http://localhost:8765/?token=valid"), True)
    assert not allow(QUrl("http://127.0.0.1:8765/other?token=valid"), True)
    assert not allow(QUrl("http://127.0.0.1/"), True)
    bridge = HudBridge()
    hud_path = bridge.html_path.resolve()
    local_url = QUrl(bridge.local_hud_url)
    assert allow(local_url, True)
    assert not allow(QUrl.fromLocalFile(str(hud_path)), True)
    assert not allow(
        QUrl.fromLocalFile(str(hud_path.parent / "other.html")), True
    )
    assert not allow(QUrl("https://mira-humanoid.vercel.app/"), True)
    assert allow(QUrl("https://mira-humanoid.vercel.app/"), False)
    assert not allow(QUrl("https://example.com/"), False)
    assert not allow(QUrl("http://mira-humanoid.vercel.app/"), False)
    assert not allow(QUrl("https://mira-humanoid.vercel.app:444/"), False)


def test_bridge_hud_receives_runtime_and_assistant_state():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    bridge = HudBridge(port=port)
    bridge.set_runtime(
        {
            "skills": {"active": 2, "total": 4},
            "task": {
                "status": "awaiting_confirmation",
                "completed": 1,
                "total": 2,
                "progress": 50,
            },
        }
    )
    bridge.set_state("THINKING")
    bridge._stats_loop = lambda: bridge._stop.wait()

    try:
        bridge.start(window="none")
        event_url = bridge.url + "events?token=" + bridge._access_token
        request = Request(
            event_url,
            headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        with urlopen(request, timeout=2) as response:
            event = json.loads(response.readline().decode("utf-8")[6:])
        assert event["type"] == "hello"
        assert event["state"] == "thinking"
        assert event["runtime"]["task"]["progress"] == 50
        assert event["runtime"]["skills"] == {"active": 2, "total": 4}
        assert event["stats"]["cpu"] is None
        assert event["stats"]["temperature"] is None
    finally:
        bridge.stop()


def test_supplied_hud_has_live_telemetry_and_no_fake_gauges():
    html = HudBridge().html_path.read_text(encoding="utf-8")

    assert "new EventSource(apiUrl(API.events))" in html
    assert 'post(API.chat,{text})' in html
    assert 'humanoid:"/api/humanoid"' in html
    assert 'post(API.humanoid,{visible})' in html
    assert 'await pairBridge();if(!bridgeToken)return' in html
    assert '$("humanoid").onclick=()=>revealHumanoid(undefined,true)' in html
    assert '$("humanoidClose").onclick=()=>revealHumanoid(false,true)' in html
    assert 'IRIS · FEMMINILE (KORE)' in html
    assert 'case"voice_mode":setVoiceMode(m.active,m.voice,m.ready)' in html
    assert 'post(API.plugin,{name:plugin.name})' in html
    assert "function renderStats(stats)" in html
    assert 'url.searchParams.set("token",bridgeToken)' in html
    assert 'id="bridgeConnect" type="button" hidden>Collega a JARVIS' in html
    assert 'async function pairBridge(pendingAction="")' in html
    assert 'new URL("api/pair",bridgeBase)' in html
    assert 'async function sysAction(a){if(!bridgeConnected){if(localFileBridge){await pairBridge(a);return}' in html
    assert 'id="systemNotice" role="status" hidden' in html
    assert '$("bridgeConnect").onclick=()=>pairBridge()' in html
    assert "Bridge JARVIS non raggiungibile. Avvia o riavvia l'app desktop e riprova." in html
    assert 'case"autostart_state":setSystemActionState("autostart",m.active===true)' in html
    assert 'case"system_notice":reportSystem(String(m.message||""))' in html
    assert 'row.dataset.a=dictationActive?"dictation_stop":"dictation"' in html
    assert 'if(message)reportSystem(String(message))' in html
    assert "function tickG" not in html
    assert 'setG("CPU",s.cpu' in html
    assert 'localStorage.setItem(key,JSON.stringify(value))' in html


class _Stack:
    def __init__(self):
        self.current = None

    def setCurrentWidget(self, widget):
        self.current = widget


class _View:
    def __init__(self):
        self.urls = []

    def load(self, url):
        self.urls.append(url)


class _Signal:
    def __init__(self):
        self.messages = []

    def emit(self, message):
        self.messages.append(message)


def test_embedded_hud_loads_authenticated_same_origin_bridge_url():
    window = SimpleNamespace(
        _hud_browser_view=_View(),
        _log_sig=_Signal(),
    )
    bridge = HudBridge()
    hud_url = bridge.local_hud_url

    MainWindow._load_hud_browser(window, hud_url)
    MainWindow._load_hud_browser(window, "https://example.com/")

    assert len(window._hud_browser_view.urls) == 1
    loaded_url = window._hud_browser_view.urls[0]
    assert loaded_url.scheme() == "http"
    assert loaded_url.host() == "127.0.0.1"
    assert loaded_url.path() == "/"
    query = QUrlQuery(loaded_url)
    assert query.queryItemValue(
        "token", QUrl.ComponentFormattingOption.FullyDecoded
    ) == bridge._access_token
    assert window._log_sig.messages == [
        "SYS: HUD must use the local JARVIS file or bridge."
    ]


def test_embedded_hud_becomes_active_and_falls_back_on_load_error():
    class _Activity:
        def __init__(self):
            self.started = 0
            self.stopped = 0

        def start(self):
            self.started += 1

        def stop(self):
            self.stopped += 1

    class _Panel:
        def __init__(self):
            self.hidden = False

        def hide(self):
            self.hidden = True

    browser, main_stack, center_stack = object(), _Stack(), _Stack()
    native_stops = []
    native = SimpleNamespace(stop_animations=lambda: native_stops.append(True))
    scanline, title_glow = _Activity(), _Activity()
    header, content, footer = _Panel(), _Panel(), _Panel()
    window = SimpleNamespace(
        _hud_browser_view=browser,
        _hud_browser_loaded=False,
        hud=native,
        _hud_cam_stack=center_stack,
        _main_content_stack=main_stack,
        _header_panel=header,
        _content_panel=content,
        _footer_panel=footer,
        _scanline=scanline,
        _title_glow=title_glow,
        _center_split=SimpleNamespace(setSizes=lambda _sizes: None, height=lambda: 600),
        setWindowTitle=lambda _title: None,
        _log_sig=_Signal(),
    )

    MainWindow._on_hud_browser_load_finished(window, True)
    assert window._hud_browser_loaded
    assert center_stack.current is browser
    assert main_stack.current is center_stack
    assert header.hidden and content.hidden and footer.hidden
    assert native_stops == [True]
    assert scanline.stopped == 1
    assert title_glow.stopped == 1

    MainWindow._on_hud_browser_load_finished(window, False)
    assert not window._hud_browser_loaded
    assert center_stack.current is native
    assert scanline.started == 1
    assert title_glow.started == 1
    assert window._log_sig.messages == [
        "SYS: Embedded HUD failed to load; using the native HUD instead."
    ]
