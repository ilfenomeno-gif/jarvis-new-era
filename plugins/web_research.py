"""Web research: Tavily search + safe page fetch (standard library only).

The API key is read from TAVILY_API_KEY in the Jarvis process environment and is
never stored in config. Without a key, search answers "not configured" and makes
no network call. fetch() works without a key but refuses non-public addresses
(SSRF guard), re-checked on every redirect hop.
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

TAVILY_URL = "https://api.tavily.com/search"
_TIMEOUT_SECONDS = 20.0
_MAX_RESPONSE_BYTES = 1_000_000
_MAX_SEARCH_RESULTS = 10
_MAX_FETCH_CHARS = 20_000
_MAX_REDIRECTS = 4
_TOPICS = ("general", "news", "finance")

PLUGIN = {
    "name": "web_research",
    "description": (
        "Real web search and page reading. action='search' queries the web "
        "(Tavily) and returns titles, URLs, snippets and dates; action='fetch' "
        "downloads one public http(s) page and returns its text. Use for current "
        "facts and documentation. Do NOT use for local files or n8n workflows."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "'search' or 'fetch'"},
            "query": {"type": "STRING", "description": "Search query (for search)"},
            "max_results": {"type": "INTEGER", "description": "1-10, default 5 (for search)"},
            "topic": {"type": "STRING", "description": "general | news | finance (for search)"},
            "url": {"type": "STRING", "description": "Public http(s) URL (for fetch)"},
            "max_chars": {"type": "INTEGER", "description": "Max characters returned by fetch"},
        },
        "required": ["action"],
    },
    # Needs TAVILY_API_KEY from the Jarvis environment, which the sandbox scrubs.
    "sandboxed": False,
}


class WebResearchError(Exception):
    pass


# -- transport (replaced in tests) --------------------------------------
class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        self.hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops += 1
        if self.hops > _MAX_REDIRECTS:
            raise WebResearchError("too many redirects")
        _assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_request(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> tuple[int, str, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_SafeRedirects())
    try:
        with opener.open(request, timeout=timeout) as response:
            data = response.read(_MAX_RESPONSE_BYTES + 1)
            return response.status, response.headers.get("Content-Type", ""), data[:_MAX_RESPONSE_BYTES]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", "") if exc.headers else "", exc.read(2000)


def _assert_public_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebResearchError("only http(s) URLs are allowed")
    if parsed.username or parsed.password:
        raise WebResearchError("URLs with credentials are not allowed")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise WebResearchError(f"cannot resolve host: {exc}") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        if not address.is_global:
            raise WebResearchError("URL resolves to a non-public address")


# -- search -------------------------------------------------------------
def search(query: str, max_results: int = 5, topic: str = "general") -> dict:
    api_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not api_key:
        return {"ok": False, "configured": False, "error": "not configured: set TAVILY_API_KEY", "results": []}
    query = str(query or "").strip()
    if not query:
        return {"ok": False, "configured": True, "error": "query is required", "results": []}
    topic = topic if topic in _TOPICS else "general"
    try:
        count = max(1, min(int(max_results), _MAX_SEARCH_RESULTS))
    except (TypeError, ValueError):
        count = 5
    payload = json.dumps(
        {"query": query, "max_results": count, "topic": topic, "include_published_date": True}
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "jarvis-web-research/1.0",
    }
    try:
        status, _ctype, raw = _http_request("POST", TAVILY_URL, headers, payload, _TIMEOUT_SECONDS)
    except (OSError, WebResearchError) as exc:
        return {"ok": False, "configured": True, "error": f"{type(exc).__name__}: {exc}", "results": []}
    if status != 200:
        return {"ok": False, "configured": True, "error": f"Tavily returned HTTP {status}", "results": []}
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return {"ok": False, "configured": True, "error": "Tavily returned invalid JSON", "results": []}
    results = []
    for item in data.get("results", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        results.append(
            {
                "title": str(item.get("title") or "")[:200],
                "url": item["url"],
                "snippet": str(item.get("content") or "")[:600],
                "date": item.get("published_date") or None,
            }
        )
    return {"ok": True, "configured": True, "query": query, "results": results[:count]}


# -- fetch --------------------------------------------------------------
class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "head", "svg"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth and data.strip():
            self.parts.append(data.strip() + " ")


def fetch(url: str, max_chars: int = 8000) -> dict:
    try:
        limit = max(200, min(int(max_chars), _MAX_FETCH_CHARS))
    except (TypeError, ValueError):
        limit = 8000
    try:
        _assert_public_url(str(url or ""))
        status, ctype, raw = _http_request(
            "GET", url, {"User-Agent": "jarvis-web-research/1.0", "Accept": "text/html,text/plain,*/*;q=0.5"}, None, _TIMEOUT_SECONDS
        )
    except (OSError, WebResearchError) as exc:
        return {"ok": False, "url": url, "error": f"{type(exc).__name__}: {exc}"}
    if status != 200:
        return {"ok": False, "url": url, "error": f"HTTP {status}"}
    text = raw.decode("utf-8", errors="replace")
    if "html" in ctype.lower() or text.lstrip().lower().startswith(("<!doctype", "<html")):
        extractor = _TextExtractor()
        extractor.feed(text)
        text = "".join(extractor.parts)
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return {"ok": True, "url": url, "content": text[:limit], "truncated": len(text) > limit}


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action", "")).strip().lower()
    try:
        if action == "search":
            result = search(
                parameters.get("query", ""),
                parameters.get("max_results") or 5,
                str(parameters.get("topic") or "general"),
            )
        elif action == "fetch":
            result = fetch(parameters.get("url", ""), parameters.get("max_chars") or 8000)
        else:
            result = {"ok": False, "error": "web_research supports only 'search' and 'fetch'"}
    except Exception as exc:  # noqa: BLE001 - always return a structured error
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return json.dumps(result, ensure_ascii=False)
