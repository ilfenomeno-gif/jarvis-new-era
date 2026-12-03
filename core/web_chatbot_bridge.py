"""Extensible persistent-browser bridge for web AI chatbots (DeepSeek, ChatGPT, Claude, Perplexity)."""

from __future__ import annotations

import contextlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.browser_automation import BrowserAutomation, BrowserBackend, PlaywrightBrowser

_BASE_DIR = Path(__file__).resolve().parents[1]

_LOGIN_URL_RE = re.compile(r"(?:/sign[-_]?in\b|/log[-_]?in\b|/auth\b|accounts\.google\.com)", re.IGNORECASE)
_CAPTCHA_RE = re.compile(
    r"(?:verify you are human|verifica di essere un essere umano|cloudflare|"
    r"cf-turnstile|hcaptcha|recaptcha|just a moment\.\.\.)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WebChatbotAdapter:
    name: str
    url: str
    input_selectors: tuple[str, ...]
    response_selectors: tuple[str, ...]
    stop_selectors: tuple[str, ...]
    send_selectors: tuple[str, ...] = ()
    new_chat_selectors: tuple[str, ...] = ()
    deepthink_text: str = ""
    search_text: str = ""


ADAPTERS: dict[str, WebChatbotAdapter] = {
    "deepseek": WebChatbotAdapter(
        name="deepseek",
        url="https://chat.deepseek.com/",
        input_selectors=("textarea#chat-input", "textarea", "[contenteditable='true']"),
        response_selectors=(".ds-markdown", "[data-role='assistant']", "main article"),
        stop_selectors=("button[aria-label*='Stop' i]", "div[role='button']:has-text('Stop')"),
        new_chat_selectors=("button:has-text('New chat')", "a:has-text('New chat')"),
        deepthink_text="DeepThink",
        search_text="Search",
    ),
    "chatgpt": WebChatbotAdapter(
        name="chatgpt",
        url="https://chatgpt.com/",
        input_selectors=("textarea#prompt-textarea", "#prompt-textarea", "textarea"),
        response_selectors=("[data-message-author-role='assistant']", "main article"),
        stop_selectors=("button[data-testid='stop-button']", "button[aria-label*='Stop' i]"),
        new_chat_selectors=("a[href='/']", "button[aria-label*='New chat' i]"),
    ),
    "claude": WebChatbotAdapter(
        name="claude",
        url="https://claude.ai/",
        input_selectors=("[contenteditable='true'][role='textbox']", "textarea", "[contenteditable='true']"),
        response_selectors=(".font-claude-message", "[data-is-streaming='false']", "main article"),
        stop_selectors=("button[aria-label*='Stop' i]",),
        new_chat_selectors=("a[href='/new']", "button[aria-label*='New chat' i]"),
    ),
    "perplexity": WebChatbotAdapter(
        name="perplexity",
        url="https://www.perplexity.ai/",
        input_selectors=("textarea", "[contenteditable='true']"),
        response_selectors=(".prose", "main"),
        stop_selectors=("button[aria-label*='Stop' i]",),
        new_chat_selectors=("button[aria-label*='New Thread' i]",),
    ),
    "generic": WebChatbotAdapter(
        name="generic",
        url="",
        input_selectors=("textarea", "[role='textbox']", "[contenteditable='true']"),
        response_selectors=("[data-message-author-role='assistant']", ".markdown", ".prose", "main"),
        stop_selectors=("button[aria-label*='Stop' i]",),
    ),
}


def default_chatbot_profile_dir() -> Path:
    override = os.environ.get("JARVIS_CHATBOT_PROFILE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return _BASE_DIR / "data" / "jarvis_browser_profile"


def detect_human_gate(url: str, page_text: str) -> str | None:
    """Detect login screens or anti-bot challenges; never attempt bypasses."""
    if _CAPTCHA_RE.search(page_text or ""):
        return "human_verification_required"
    if _LOGIN_URL_RE.search(url or ""):
        return "login_required"
    lowered = (page_text or "").casefold()
    if any(marker in lowered for marker in ("sign in to continue", "accedi per continuare", "log in with")):
        return "login_required"
    return None


def get_adapter(provider: str = "deepseek", custom_url: str | None = None) -> WebChatbotAdapter:
    key = str(provider or "deepseek").strip().casefold()
    if key not in ADAPTERS:
        raise ValueError(f"Unsupported chatbot provider {provider!r}; use {', '.join(sorted(ADAPTERS))}.")
    adapter = ADAPTERS[key]
    if custom_url:
        return WebChatbotAdapter(
            name=adapter.name,
            url=custom_url.strip(),
            input_selectors=adapter.input_selectors,
            response_selectors=adapter.response_selectors,
            stop_selectors=adapter.stop_selectors,
            send_selectors=adapter.send_selectors,
            new_chat_selectors=adapter.new_chat_selectors,
            deepthink_text=adapter.deepthink_text,
            search_text=adapter.search_text,
        )
    if not adapter.url:
        raise ValueError("custom_url is required when using the 'generic' chatbot provider.")
    return adapter


class WebChatbotBridge:
    """Persistent visible-Chrome bridge to interact with web AI chatbots."""

    def __init__(
        self,
        *,
        browser: BrowserAutomation | None = None,
        backend: BrowserBackend | None = None,
        profile_dir: str | Path | None = None,
        poll_interval_s: float = 0.5,
        stable_window_s: float = 1.5,
    ) -> None:
        if browser is not None:
            self.browser = browser
        elif backend is not None:
            self.browser = BrowserAutomation(backend)
        else:
            target_profile = Path(profile_dir) if profile_dir else default_chatbot_profile_dir()
            self.browser = BrowserAutomation(
                PlaywrightBrowser(
                    headless=False,
                    timeout_ms=15_000,
                    user_data_dir=target_profile,
                )
            )
        self.poll_interval_s = max(0.05, float(poll_interval_s))
        self.stable_window_s = max(0.2, float(stable_window_s))
        self.active_provider: str | None = None

    def _first_matching_selector(self, selectors: tuple[str, ...]) -> str | None:
        for sel in selectors:
            if self.browser.find_element(sel) is not None:
                return sel
        return None

    def _collect_responses(self, adapter: WebChatbotAdapter) -> list[str]:
        for sel in adapter.response_selectors:
            items = [item.strip() for item in self.browser.get_all_texts(sel) if item and item.strip()]
            if items:
                return items
        return []

    def _is_generating(self, adapter: WebChatbotAdapter) -> bool:
        return self._first_matching_selector(adapter.stop_selectors) is not None

    def _gate_check(self, adapter: WebChatbotAdapter) -> dict[str, Any] | None:
        url = self.browser.get_url()
        body_text = ""
        if self.browser.find_element("body") is not None:
            body_text = self.browser.get_text("body")
        gate = detect_human_gate(url, body_text)
        if gate:
            return {
                "status": "needs_user_action",
                "reason": gate,
                "provider": adapter.name,
                "url": url,
                "message": (
                    f"{adapter.name} richiede autenticazione o verifica umana nella finestra Chrome dedicata. "
                    "Completala manualmente e poi ripeti il comando."
                ),
            }
        return None

    def open_provider(self, provider: str = "deepseek", custom_url: str | None = None) -> dict[str, Any]:
        adapter = get_adapter(provider, custom_url)
        self.browser.start()
        self.browser.navigate(adapter.url)
        self.active_provider = adapter.name
        blocked = self._gate_check(adapter)
        if blocked:
            return blocked
        ready = self._first_matching_selector(adapter.input_selectors) is not None
        return {
            "status": "ready" if ready else "loaded",
            "provider": adapter.name,
            "url": self.browser.get_url(),
            "input_ready": ready,
        }

    def ask(
        self,
        prompt: str,
        *,
        provider: str = "deepseek",
        custom_url: str | None = None,
        deepthink: bool = False,
        search: bool = False,
        timeout_s: float = 90.0,
    ) -> dict[str, Any]:
        text = str(prompt or "").strip()
        if not text:
            raise ValueError("prompt must not be empty.")
        adapter = get_adapter(provider, custom_url)
        self.browser.start()
        current_url = self.browser.get_url()
        if current_url == "about:blank" or (
            adapter.name != "generic" and adapter.name not in current_url.casefold()
        ):
            self.browser.navigate(adapter.url)
        self.active_provider = adapter.name

        blocked = self._gate_check(adapter)
        if blocked:
            return blocked

        input_sel = self._first_matching_selector(adapter.input_selectors)
        if input_sel is None:
            return {
                "status": "needs_user_action",
                "reason": "input_not_found_login_may_be_required",
                "provider": adapter.name,
                "url": self.browser.get_url(),
            }

        if deepthink and adapter.deepthink_text:
            with contextlib.suppress(LookupError):
                self.browser.click_text(adapter.deepthink_text)
        if search and adapter.search_text:
            with contextlib.suppress(LookupError):
                self.browser.click_text(adapter.search_text)

        before = self._collect_responses(adapter)
        before_count = len(before)
        before_last = before[-1] if before else ""

        self.browser.type_text(input_sel, text)
        send_sel = self._first_matching_selector(adapter.send_selectors)
        if send_sel is not None:
            self.browser.click(send_sel)
        else:
            self.browser.press_key(input_sel, "Enter")

        deadline = time.monotonic() + max(1.0, float(timeout_s))
        latest_reply = ""
        stable_since: float | None = None

        while time.monotonic() < deadline:
            current = self._collect_responses(adapter)
            generating = self._is_generating(adapter)
            candidate = ""
            if len(current) > before_count or (current and current[-1] != before_last):
                candidate = current[-1]

            if candidate:
                if candidate != latest_reply or generating:
                    latest_reply = candidate
                    stable_since = None if generating else time.monotonic()
                else:
                    if stable_since is None:
                        stable_since = time.monotonic()
                    if time.monotonic() - stable_since >= self.stable_window_s:
                        return {
                            "status": "ok",
                            "provider": adapter.name,
                            "url": self.browser.get_url(),
                            "response": latest_reply,
                        }
            time.sleep(self.poll_interval_s)

        return {
            "status": "timeout" if not latest_reply else "partial",
            "provider": adapter.name,
            "url": self.browser.get_url(),
            "response": latest_reply,
        }

    def read_last_response(self, provider: str = "deepseek", custom_url: str | None = None) -> dict[str, Any]:
        adapter = get_adapter(provider or self.active_provider or "deepseek", custom_url)
        items = self._collect_responses(adapter)
        return {
            "status": "ok" if items else "empty",
            "provider": adapter.name,
            "url": self.browser.get_url(),
            "response": items[-1] if items else "",
            "message_count": len(items),
        }

    def new_chat(self, provider: str = "deepseek", custom_url: str | None = None) -> dict[str, Any]:
        adapter = get_adapter(provider or self.active_provider or "deepseek", custom_url)
        btn = self._first_matching_selector(adapter.new_chat_selectors)
        if btn is not None:
            self.browser.click(btn)
        else:
            self.browser.navigate(adapter.url)
        return {"status": "ok", "provider": adapter.name, "url": self.browser.get_url()}

    def status(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "active_provider": self.active_provider,
            "profile_dir": str(default_chatbot_profile_dir()),
            "supported_providers": sorted(ADAPTERS),
        }

    def close(self) -> None:
        """Close the underlying browser backend cleanly."""
        self.browser.close()
