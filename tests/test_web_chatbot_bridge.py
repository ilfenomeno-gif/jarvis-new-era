from __future__ import annotations

import json

from actions.web_chatbot import web_chatbot
from core.browser_automation import MockBrowser
from core.tool_router import ToolRouter
from core.web_chatbot_bridge import WebChatbotBridge, detect_human_gate


def test_detect_human_gate_catches_login_and_captcha_without_bypass():
    assert detect_human_gate("https://chat.deepseek.com/sign_in", "") == "login_required"
    assert detect_human_gate("https://example.test", "Please verify you are human") == "human_verification_required"
    assert detect_human_gate("https://chat.deepseek.com/", "Ask DeepSeek anything") is None


def test_web_chatbot_bridge_pauses_on_login_and_reads_deepseek_response():
    class _LoginRedirectMock(MockBrowser):
        def navigate(self, url: str) -> str:
            super().navigate(url)
            self.current_url = "https://chat.deepseek.com/sign_in"
            return self.current_url

    mock = _LoginRedirectMock(elements={"body"})
    mock.text_by_selector["body"] = "Sign in to continue"
    bridge = WebChatbotBridge(backend=mock, poll_interval_s=0.05, stable_window_s=0.1)

    gated = bridge.open_provider("deepseek")
    assert gated["status"] == "needs_user_action"
    assert gated["reason"] == "login_required"
    bridge.browser.close()

    # Simulated logged-in session + stable assistant response
    class _StreamingMock(MockBrowser):
        def navigate(self, url: str) -> str:
            res = super().navigate(url)
            self.text_by_selector["body"] = "DeepSeek ready"
            return res

        def press_key(self, selector: str, key: str) -> None:
            super().press_key(selector, key)
            self.texts_by_selector[".ds-markdown"] = ["Ecco la spiegazione di DeepSeek sui due algoritmi."]

    stream_mock = _StreamingMock(elements={"body", "textarea#chat-input"})
    ready_bridge = WebChatbotBridge(backend=stream_mock, poll_interval_s=0.05, stable_window_s=0.1)

    unconfirmed = json.loads(
        web_chatbot({"action": "ask", "prompt": "Ciao DeepSeek"}, web_chatbot_bridge=ready_bridge)
    )
    assert unconfirmed["ok"] is False
    assert unconfirmed["error"] == "explicit_confirmation_required"

    asked = json.loads(
        web_chatbot(
            {"action": "ask", "provider": "deepseek", "prompt": "Spiega FFT", "confirmed": True},
            web_chatbot_bridge=ready_bridge,
        )
    )
    assert asked["status"] == "ok"
    assert asked["provider"] == "deepseek"
    assert "spiegazione di DeepSeek" in asked["response"]

    last = json.loads(web_chatbot({"action": "read_last", "provider": "deepseek"}, web_chatbot_bridge=ready_bridge))
    assert last["status"] == "ok"
    assert "FFT" not in last["response"] or "DeepSeek" in last["response"]
    ready_bridge.browser.close()


def test_tool_router_selects_new_tools_when_requested():
    declarations = [
        {"name": "screen_assistant"},
        {"name": "terminal_assistant"},
        {"name": "study_whiteboard"},
        {"name": "web_chatbot"},
        {"name": "web_search"},
    ]
    router = ToolRouter()
    assert "web_chatbot" in [t["name"] for t in router.select_for_request("Chiedi a DeepSeek una cosa", declarations)]
    assert "study_whiteboard" in [t["name"] for t in router.select_for_request("Crea una mappa mentale sulla cellula", declarations)]
    assert "terminal_assistant" in [t["name"] for t in router.select_for_request("Trova file *.py con uno script python", declarations)]
    assert "terminal_assistant" in [t["name"] for t in router.select_for_request("cerca il file readme.md nella cartella docs", declarations)]
    assert "study_whiteboard" in [t["name"] for t in router.select_for_request("apri mappe concetuale", declarations)]

