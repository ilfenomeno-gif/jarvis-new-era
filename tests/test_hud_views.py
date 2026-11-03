"""Tests for the original map HUD, Iris reveal phrase, top view, and layout scale."""
from __future__ import annotations

from pathlib import Path

from actions import hud_control as hc


class _Player:
    def __init__(self):
        self.commands = []

    def hud_command(self, action, **kw):
        self.commands.append((action, kw))


def test_hud_html_has_top_view_humanoid_scale():
    html = (Path("core") / "jarvis_hud.html").read_text(encoding="utf-8")
    assert "<title>JARVIS Mark-LIV · Mappa 3D</title>" in html
    assert "<body>" in html
    assert "chat-only" not in html
    assert 'id="humanoidWrap" hidden' in html
    assert 'id="irisLoading" role="status" aria-live="polite">CONNESSIONE A IRIS…' in html
    assert 'CARICAMENTO LENTO · PUOI TORNARE ALLA HUD' in html
    assert '#humanoidWrap.iris-frame-ready #humanoidFrame{opacity:1}' in html
    assert 'humanoidFrame.addEventListener("load",()=>{if(!humanoidLoadPending)return' in html
    assert '#humanoidWrap{position:fixed;inset:0;width:100vw;height:100vh' in html
    assert 'body.iris-mode .hud>*:not(#info){display:none!important}' in html
    assert 'body.iris-mode #tabs,body.iris-mode #tr{display:none!important}' in html
    assert 'body.iris-mode #chat{display:flex!important}' in html
    assert 'width:min(310px,calc(100vw - 28px))' in html
    assert 'height:min(24vh,165px);min-height:105px' in html
    assert 'background:rgba(25,10,35,.97)' in html
    assert 'body.iris-mode #msgs .m{font-size:12px' in html
    assert 'body.iris-mode #msgs .m.u{border-color:#ff79c8' in html
    assert 'body.iris-mode #q{padding:5px 7px;font-size:13px;color:#ffe5f3' in html
    assert '.viewctl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))' in html
    assert 'id="mic" type="button" aria-label="Avvia dettatura offline"' in html
    assert 'case"dictation_state":setDictationState' in html
    assert 'case"dictation_busy":setDictationBusy' in html
    assert 'case"set_input":appendDictationText' in html
    assert '$("mic").onclick=()=>sysAction(dictationActive?"dictation_stop":"dictation")' in html
    assert '["127.0.0.1","localhost"].includes(location.hostname)&&location.port==="8765"' in html
    assert 'location.protocol==="file:"&&!bridgeConnected' in html
    assert 'HUD locale: collega il runtime desktop per attivare la chat.' in html
    assert 'case"speak":amp=m.on?' in html and 'setJarvisSpeech(m.on===true)' in html
    assert 'setJarvisSpeech(m.speaking===true)' in html
    assert 'id="humanoidVoiceStatus" role="status" aria-live="polite"' in html
    assert 'irisVisible?"IRIS · FEMMINILE (KORE)"' in html
    assert '" · IN RIPRODUZIONE":" · IN ATTESA"' in html
    assert '@keyframes voicePulse' in html
    assert 'if(location.protocol==="file:"&&!bridgeConnected)' in html
    assert "backdrop-filter:blur" not in html
    assert "filter:brightness" not in html
    assert 'document.body.classList.toggle("iris-mode",on)' in html
    assert 'function activateChat()' in html
    assert 'function setVisualMode(mode,force=false)' in html
    assert 'case"map_view":setVisualMode("map",true)' in html
    assert 'setVisualMode("map",true);$("topview")' in html
    assert 'document.body.classList.contains("iris-mode")&&!force)return' in html
    assert 'command=n.replace(/[^\\w\\s]/g,"").replace(/\\s+/g," ").trim()' in html
    assert '["iris rivelati","iris rivela","iris rileva"].includes(command)' in html
    assert 'if(command==="iris nasconditi"){revealHumanoid(false,true);return}' in html
    assert html.index('["iris rivelati","iris rivela","iris rileva"]') < html.index(
        'if(location.protocol==="file:"&&!bridgeConnected)'
    )
    assert 'cancelAnimationFrame(renderFrame)' in html
    assert 'function resumeHudRendering(){gevOpening=false;' in html
    assert 'setPixelRatio(Math.min(devicePixelRatio||1,1.25))' in html
    assert 'now-lastRender<1000/30' in html
    assert 'src="about:blank"' in html
    assert 'let visualMode="map"' in html
    assert 'setVisualMode("mira")' not in html
    assert 'id="humanoidFrame"' in html
    assert 'const HUMANOID_URL="https://mira-humanoid.vercel.app/"' in html
    assert 'if(!humanoidLoaded){humanoidLoaded=true;humanoidLoadPending=true' in html
    assert 'humanoidFrame.src=HUMANOID_URL' in html
    assert 'humanoidLoaded=false;humanoidFrame.src="about:blank"' in html
    assert '$("chat").insertBefore($("bridgeConnect"),$("inrow"))' in html
    assert '$("info").insertBefore($("bridgeConnect"),$("chat"))' in html
    assert 'const visible=!wrap.hidden;if(on===visible)return' in html
    assert 'id="mapview"' in html
    assert 'id="hudHide"' in html
    assert 'id="hudRestore"' in html
    assert 'window.jarvisHudMessage=' in html
    assert 'body.hud-hidden .hud{display:none}' in html
    assert 'body.hud-hidden #hudRestore{display:block}' in html
    assert 'function setVisualMode(mode,force=false)' in html
    assert 'case"map_view":setVisualMode' in html
    assert 'function pick(id,open=true){if(open)setVisualMode("map")' in html
    assert 'function openSystem(id,tr){if(!tr&&touring)' in html and \
           'setVisualMode("map");if((id||"main")===view)' in html
    # top view
    assert 'id="topview"' in html
    assert "setTopView" in html
    assert 'tP=1.5' in html
    # humanoid
    assert 'id="humanoidWrap"' in html
    assert "revealHumanoid" in html
    assert 'allow="autoplay; microphone; camera"' in html
    # layout scale
    assert 'id="scale"' in html
    assert 'type="range"' in html
    # command handlers
    assert 'case"top_view":setTopView' in html
    assert 'case"reveal":revealHumanoid' in html


def test_hud_control_top_view_and_reveal():
    p = _Player()
    assert hc.hud_control({"action": "top_view"}, player=p).startswith("status=done")
    assert p.commands[-1] == ("top_view", {})
    p2 = _Player()
    assert hc.hud_control({"action": "top_view", "on": True}, player=p2).startswith("status=done")
    assert p2.commands[-1] == ("top_view", {"on": True})
    p3 = _Player()
    assert hc.hud_control({"action": "reveal", "on": True}, player=p3).startswith("status=done")
    assert p3.commands[-1] == ("reveal", {"on": True})
    p4 = _Player()
    assert hc.hud_control({"action": "map_view"}, player=p4).startswith("status=done")
    assert p4.commands[-1] == ("map_view", {})


def test_hud_control_new_actions_in_contract():
    assert "top_view" in hc.TOOL["parameters"]["properties"]["action"]["description"] or \
           "top_view" in hc.TOOL["description"]
    assert "reveal" in hc.TOOL["description"]
    assert "map_view" in hc.TOOL["description"]


def test_rivelati_phrase_routes_to_reveal():
    """The spoken phrase "Iris rivelati" triggers the reveal command."""
    import main as main_module
    import inspect
    text_src = inspect.getsource(main_module.JarvisLive._on_text_command)
    voice_src = inspect.getsource(main_module.JarvisLive._route_voice_transcript)
    assert "_hud_visibility_request" in text_src
    assert "_hud_visibility_request" in voice_src
    assert "_set_hud_humanoid_visible" in text_src
    assert "_set_hud_humanoid_visible" in voice_src


def test_hud_visibility_phrase_supports_iris_reveal_variants():
    from main import JarvisLive

    assert JarvisLive._hud_visibility_request("Iris rivelati!") is True
    assert JarvisLive._hud_visibility_request("  IRIS   RIVELATI  ") is True
    assert JarvisLive._hud_visibility_request("Iris rivela") is True
    assert JarvisLive._hud_visibility_request("Iris rileva") is True
    assert JarvisLive._hud_visibility_request("Iris nasconditi.") is False
    assert JarvisLive._hud_visibility_request("Mira rivelati") is None
    assert JarvisLive._hud_visibility_request("rivelati nella scena") is None
    assert JarvisLive._hud_visibility_request("Puoi rivelarti?") is None


def test_iris_visibility_switches_live_voice_without_changing_jarvis_preference():
    from main import JarvisLive

    class _Hud:
        def command(self, *args, **kwargs):
            pass

    class _Ui:
        def write_log(self, _message):
            pass

    live = object.__new__(JarvisLive)
    live._iris_active = False
    live._iris_greeting_pending = False
    live._session_voice = "Charon"
    live.session = object()
    class _HudWithCommands(_Hud):
        def __init__(self):
            self.commands = []

        def command(self, *args, **kwargs):
            self.commands.append((args, kwargs))

    live._hud = _HudWithCommands()
    live.ui = _Ui()
    reconnects = []
    live.request_reconnect = lambda **kwargs: reconnects.append(kwargs)
    live.speak = lambda _text: None

    live._set_hud_humanoid_visible(True)

    assert live._iris_active is True
    assert live._iris_greeting_pending is True
    assert live._hud.commands[-1] == (
        ("voice_mode",),
        {"active": True, "voice": "Kore", "ready": False},
    )
    assert reconnects == [
        {"keep_context": False, "reason": "Iris voice mode"}
    ]

    live._session_voice = "Kore"
    live._set_hud_humanoid_visible(False)

    assert live._iris_active is False
    assert live._iris_greeting_pending is False
    assert live._hud.commands[-1] == (
        ("voice_mode",),
        {"active": False, "voice": "Charon", "ready": False},
    )
    assert reconnects == [
        {"keep_context": False, "reason": "Iris voice mode"},
        {"keep_context": False, "reason": "Iris voice mode"},
    ]


def test_live_voice_selection_uses_iris_override_only_when_visible(monkeypatch):
    import main as main_module

    monkeypatch.setattr(main_module, "get_voice", lambda: "Charon")
    monkeypatch.setattr(main_module, "get_iris_voice", lambda: "Kore")
    live = object.__new__(main_module.JarvisLive)

    assert live._voice_for_current_mode() == "Charon"
    live._iris_active = True
    assert live._voice_for_current_mode() == "Kore"
