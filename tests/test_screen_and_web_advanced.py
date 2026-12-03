from __future__ import annotations

import json

from actions.browser_automation import browser_automation
from actions.screen_assistant import screen_assistant
from core import computer_use
from core.browser_automation import BrowserAutomation, MockBrowser


def test_mock_browser_forward_scroll_elements_full_read_and_highlight():
    mock = MockBrowser(elements={"button.save", "label:Email", "body"})
    mock.text_by_selector["body"] = (
        "# Titolo Principale\n"
        "Questa pagina spiega Python e intelligenza artificiale.\n"
        "Un secondo paragrafo parla ancora di Python."
    )
    browser = BrowserAutomation(mock)
    browser.start()
    browser.navigate("https://example.test/one")
    browser.navigate("https://example.test/two")

    assert browser.go_back() == "https://example.test/one"
    assert browser.go_forward() == "https://example.test/two"

    scrolled = browser.scroll_page("down", 400)
    assert scrolled["scroll_y"] == 400
    assert browser.scroll_page("top")["scroll_y"] == 0

    elements = browser.list_interactive_elements()
    assert any(item["selector"] == "button.save" for item in elements)

    page = browser.read_full_page(max_chars=200, section_index=0)
    assert page["headings"] == ["Titolo Principale"]
    assert "intelligenza artificiale" in page["text"]
    assert page["has_more"] is False

    hl = browser.find_and_highlight(["python", "pagina"])
    assert hl["total_matches"] == 3
    assert hl["by_keyword"]["python"] == 2
    assert browser.clear_highlights() == 2
    browser.close()


def test_actions_browser_automation_new_actions_confirmed():
    mock = MockBrowser(elements={"body", "button.next"})
    mock.text_by_selector["body"] = "Guida completa a DeepSeek e mappe."
    browser = BrowserAutomation(mock)
    browser.start()
    browser.navigate("https://example.test/a")
    browser.navigate("https://example.test/b")

    assert "Ask the user for explicit confirmation" in browser_automation(
        {"action": "forward"}, browser_automation_client=browser
    )
    assert "https://example.test/a" in browser_automation(
        {"action": "back", "confirmed": True}, browser_automation_client=browser
    )
    assert "https://example.test/b" in browser_automation(
        {"action": "forward", "confirmed": True}, browser_automation_client=browser
    )
    explained = json.loads(
        browser_automation(
            {"action": "explain_page", "keywords": ["DeepSeek"], "confirmed": True},
            browser_automation_client=browser,
        )
    )
    assert explained["highlights"]["total_matches"] == 1
    assert "Guida completa" in explained["page"]["text"]
    browser.close()


def test_screen_assistant_unblocked_read_and_confirmed_click(monkeypatch):
    mock = MockBrowser(elements={"body", "button:Invia"})
    mock.text_by_selector["body"] = "Benvenuto nella pagina di test per evidenziare parole chiave."
    browser = BrowserAutomation(mock)
    browser.start()

    monkeypatch.setattr(
        computer_use,
        "active_window_tree",
        lambda: {
            "hwnd": 101,
            "title": "Demo App",
            "process": "code.exe",
            "bounds": {"x": 0, "y": 0, "width": 1200, "height": 800},
            "controls": [
                {
                    "name": "Salva File",
                    "control_type": "Button",
                    "x": 100,
                    "y": 200,
                    "width": 80,
                    "height": 30,
                    "enabled": True,
                }
            ],
        },
    )
    monkeypatch.setattr(
        computer_use,
        "ocr_screen",
        lambda **_kw: [
            {"text": "Esporta", "confidence": 92.0, "x": 400, "y": 50, "width": 60, "height": 20}
        ],
    )
    monkeypatch.setattr(computer_use, "emergency_stop_triggered", lambda: False)
    clicks = []
    monkeypatch.setattr(
        computer_use,
        "execute_input",
        lambda payload: clicks.append(payload) or {"result": "ok"},
    )

    adv = json.loads(screen_assistant({"action": "read_advanced"}))
    assert adv["ok"] is True
    assert adv["controls"][0]["center_x"] == 140
    assert adv["controls"][0]["center_y"] == 215
    assert "Esporta" in adv["ocr_text"]

    found = json.loads(screen_assistant({"action": "find_on_screen", "query": "Salva"}))
    assert found["count"] == 1
    assert found["matches"][0]["source"] == "uia"

    denied = json.loads(screen_assistant({"action": "click_label", "label": "Salva File"}))
    assert denied["ok"] is False
    assert denied["error"] == "explicit_confirmation_required"
    assert clicks == []

    clicked = json.loads(
        screen_assistant({"action": "click_label", "label": "Salva File", "confirmed": True})
    )
    assert clicked["ok"] is True
    assert clicks[0]["x"] == 140 and clicks[0]["y"] == 215

    # Read-only web perception without confirmation
    hl = json.loads(
        screen_assistant(
            {"action": "web_highlight", "keywords": ["parole chiave"]},
            browser_automation_client=browser,
        )
    )
    assert hl["total_matches"] == 1
    full = json.loads(
        screen_assistant({"action": "web_read_full"}, browser_automation_client=browser)
    )
    assert "Benvenuto nella pagina" in full["text"]
    browser.close()
