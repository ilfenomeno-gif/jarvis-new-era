#web_search.py
import json
import re
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ── Gemini grounding quota circuit breaker ────────────────────────────────────
# The google_search grounding tool has its own small quota, separate from plain
# generation.  Once it is spent every call returns 429 — so retrying it at the
# top of every search only adds a dead round-trip before the DDG fallback runs.
# After a quota error, skip Gemini entirely for a cooldown period.
_QUOTA_COOLDOWN_SEC  = 900          # 15 minutes
_quota_blocked_until = 0.0
_quota_lock          = threading.Lock()


def _gemini_available() -> bool:
    with _quota_lock:
        return time.monotonic() >= _quota_blocked_until


def _note_gemini_error(exc: Exception) -> None:
    """Trip the breaker when the error is a quota / rate-limit rejection."""
    global _quota_blocked_until
    msg = str(exc)
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        with _quota_lock:
            already = time.monotonic() < _quota_blocked_until
            _quota_blocked_until = time.monotonic() + _QUOTA_COOLDOWN_SEC
        if not already:
            print(
                "[WebSearch] Gemini grounding quota exhausted — skipping it for "
                f"{_QUOTA_COOLDOWN_SEC // 60} min and reporting rate limit to the model."
            )


class _QuotaCooldown(RuntimeError):
    """Raised instead of calling Gemini while the quota breaker is open."""


RATE_LIMIT_MESSAGE = "Search temporarily unavailable due to rate limit"


def _rate_limited_result(query: str) -> dict:
    return {
        "query": query,
        "provider": "none",
        "results": [],
        "answer": RATE_LIMIT_MESSAGE,
        "sources_markdown": "",
        "error": RATE_LIMIT_MESSAGE,
    }


def _log_gemini_failure(context: str, exc: Exception) -> None:
    """Log a Gemini failure — silently when it is just the expected cooldown."""
    if isinstance(exc, _QuotaCooldown):
        return          # announced once when the breaker tripped; not a warning
    print(f"[WebSearch] \u26a0\ufe0f {context} failed ({exc}) — using DDG instead")


def _run_bounded(fn, timeout: float, label: str = "task"):
    """Run fn() in a daemon thread; return its result, or None if it overruns."""
    box = [None]

    def _run():
        try:
            box[0] = fn()
        except Exception as e:
            _log_gemini_failure(label, e)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        print(f"[WebSearch] {label} exceeded {timeout:.0f}s — moving on")
    return box[0]

def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = _get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"


def _get_api_key() -> str:
    try:
        from core.api_keys import gemini_api_key

        key = gemini_api_key(BASE_DIR / "config")
        if key:
            return key
    except Exception:
        pass
    try:
        with open(API_CONFIG_PATH, encoding="utf-8") as f:
            key = json.load(f).get("gemini_api_key", "")
            if key:
                return str(key)
    except Exception:
        pass
    raise RuntimeError("Gemini API key not configured.")


_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset({
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
    "ref_src", "igshid", "_hsenc", "_hsmi", "spm",
})


def canonicalize_url(raw_url: str) -> str | None:
    """Validate http/https URL and strip tracking query params and fragments."""
    if not isinstance(raw_url, str):
        return None
    candidate = raw_url.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return None
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    port = f":{parts.port}" if parts.port else ""
    kept_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        and k.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path if parts.path != "/" else ""
    query = urlencode(kept_query, doseq=True)
    return urlunsplit((scheme, f"{host}{port}", path, query, ""))


def normalize_search_results(
    query: str,
    raw_items: list[dict],
    *,
    provider: str = "",
) -> dict:
    """Normalize and deduplicate search entries by canonical URL."""
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    seen: set[str] = set()
    normalized: list[dict] = []
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        canon = canonicalize_url(str(item.get("url") or item.get("href") or ""))
        if not canon or canon in seen:
            continue
        seen.add(canon)
        domain = urlsplit(canon).hostname or ""
        title = re.sub(
            r"\s+", " ", re.sub(r"[\r\n\[\]]+", " ", str(item.get("title") or domain))
        ).strip()
        snippet = re.sub(r"\s+", " ", str(item.get("snippet") or item.get("body") or "")).strip()
        entry = {
            "title": title or domain,
            "url": canon,
            "domain": domain,
            "snippet": snippet,
            "fetched_at": fetched_at,
        }
        if item.get("source"):
            entry["source"] = str(item["source"]).strip()
        normalized.append(entry)
    return {
        "query": query,
        "provider": provider,
        "results": normalized,
        "error": "",
    }


def format_verifiable_sources(results: list[dict]) -> str:
    """Format verified clickable Markdown source links for user responses."""
    lines: list[str] = []
    for entry in results or []:
        canon = canonicalize_url(str(entry.get("url") or ""))
        if not canon:
            continue
        domain = entry.get("domain") or (urlsplit(canon).hostname or "")
        title = re.sub(
            r"\s+", " ", re.sub(r"[\r\n\[\]]+", " ", str(entry.get("title") or domain))
        ).strip()
        lines.append(f"- [{title} ({domain})]({canon})")
    if not lines:
        return ""
    return "**Fonti verificabili:**\n" + "\n".join(lines)


def _extract_grounding_sources(response) -> list[dict]:
    items: list[dict] = []
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return items
    metadata = getattr(candidates[0], "grounding_metadata", None)
    chunks = getattr(metadata, "grounding_chunks", None) or []
    for chunk in chunks:
        web = getattr(chunk, "web", None)
        if web is None:
            continue
        uri = getattr(web, "uri", None) or ""
        title = getattr(web, "title", None) or ""
        if uri:
            items.append({"title": title, "url": uri, "snippet": ""})
    return items


def _gemini_search_with_sources(query: str) -> tuple[str, list[dict]]:
    if not _gemini_available():
        raise _QuotaCooldown("Gemini grounding is in quota cooldown")

    from google import genai

    client = genai.Client(api_key=_get_api_key())
    try:
        response = client.models.generate_content(
            model="gemini-flash-latest",
            contents=query,
            config={"tools": [{"google_search": {}}]},
        )
    except Exception as e:
        _note_gemini_error(e)
        raise

    text = ""
    for part in response.candidates[0].content.parts:
        if hasattr(part, "text") and part.text:
            text += part.text

    text = text.strip()
    if not text:
        raise ValueError("Gemini returned an empty response.")
    norm = normalize_search_results(
        query, _extract_grounding_sources(response), provider="gemini",
    )
    return text, norm["results"]


def _gemini_search(query: str) -> str:
    text, sources = _gemini_search_with_sources(query)
    sources_md = format_verifiable_sources(sources)
    return f"{text}\n\n{sources_md}" if sources_md else text


def _get_ddgs():
    """
    Returns the DDGS class.  The package was renamed duckduckgo-search -> ddgs;
    the legacy package's endpoints are now rejected by DuckDuckGo (news() gets a
    403 Ratelimit, text() silently returns zero results), so warn loudly if we
    end up on it instead of failing in silence.
    """
    try:
        from ddgs import DDGS
        return DDGS
    except ImportError:
        from duckduckgo_search import DDGS
        print(
            "[WebSearch] ⚠️ Using the deprecated 'duckduckgo-search' package — "
            "DuckDuckGo blocks its endpoints, so every search will come back "
            "empty.  Fix with:  pip install -U ddgs"
        )
        return DDGS


def _ddg_search(
    query: str,
    max_results: int = 6,
    *,
    redact_errors: bool = False,
) -> list[dict]:
    DDGS = _get_ddgs()
    results = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append({
                    "title":   r.get("title",  ""),
                    "snippet": r.get("body",   ""),
                    "url":     r.get("href",   ""),
                })
    except Exception as e:
        detail = "Details redacted" if redact_errors else str(e)
        print(f"[WebSearch] ⚠️ DDG text() failed: {detail}")
    return results


def _ddg_images(query: str, max_results: int = 6) -> list[dict]:
    """Direct picture links (jpg/png) for image-to-3D, via DDG image search."""
    DDGS = _get_ddgs()
    results = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.images(query, max_results=max_results * 2):
                url = r.get("image", "")
                if url.lower().startswith(("http://", "https://")):
                    results.append({"title": r.get("title", ""), "url": url,
                                    "size": f"{r.get('width', '?')}x{r.get('height', '?')}"})
                if len(results) >= max_results:
                    break
    except Exception as e:
        print(f"[WebSearch] ⚠️ DDG images() failed: {e}")
    return results


def _images(query: str) -> str:
    found = _ddg_images(query)
    if not found:
        return f"No images found for: {query}"
    lines = [f"Images for '{query}' (direct links; pass one as image_url to generate_3d_model):"]
    lines += [f"{n}. {r['title'][:80]} [{r['size']}] {r['url']}" for n, r in enumerate(found, 1)]
    return "\n".join(lines)


def _ddg_news(query: str, max_results: int = 8) -> list[dict]:
    """DDG news search — returns actual articles, not website homepages."""
    DDGS = _get_ddgs()
    results = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.news(query, max_results=max_results):
                results.append({
                    "title":   r.get("title",  ""),
                    "snippet": r.get("body",   ""),
                    "url":     r.get("url",    ""),
                    "source":  r.get("source", ""),
                })
    except Exception as e:
        print(f"[WebSearch] ⚠️ DDG news() failed ({e}) — falling back to text search")
    # Also covers the legacy-package case, where news() returns an empty list
    # instead of raising.
    if not results:
        results = _ddg_search(query, max_results=max_results)
    return results


def _format_ddg(query: str, results: list[dict]) -> str:
    norm = normalize_search_results(query, results, provider="ddg")["results"]
    if not norm:
        return f"No results found for: {query}"

    lines = [f"Search results for: {query}\n"]
    for i, r in enumerate(norm, 1):
        lines.append(f"{i}. {r['title']} ({r['domain']})")
        if r.get("snippet"):
            lines.append(f"   {r['snippet']}")
        lines.append("")
    sources_md = format_verifiable_sources(norm)
    if sources_md:
        lines.append(sources_md)
    return "\n".join(lines).strip()


def _format_news(query: str, results: list[dict]) -> str:
    norm = normalize_search_results(query, results, provider="ddg_news")["results"]
    if not norm:
        return f"No news found for: {query}"

    lines = [f"Latest news: {query}\n"]
    for i, r in enumerate(norm, 1):
        src = f" [{r['source']}]" if r.get("source") else ""
        lines.append(f"{i}. {r['title']}{src}")
        if r.get("snippet"):
            lines.append(f"   {r['snippet'][:140]}")
        lines.append("")
    sources_md = format_verifiable_sources(norm)
    if sources_md:
        lines.append(sources_md)
    return "\n".join(lines).strip()


# ── Briefing helper ────────────────────────────────────────────────────────────

def _gemini_headlines(n: int = 5) -> tuple[list[str], str]:
    """
    Fetches current headlines via Gemini grounded search.
    Optimised for speed: minimal prompt + strict token cap.
    Returns (headline_list, raw_text_for_display).
    """
    import re

    from google import genai

    client = genai.Client(api_key=_get_api_key())
    response = client.models.generate_content(
        model="gemini-flash-latest",
        contents=f"Current world news: {n} headlines. Numbered list, titles only.",
        config={"tools": [{"google_search": {}}]},
    )

    raw = ""
    for part in response.candidates[0].content.parts:
        if hasattr(part, "text") and part.text:
            raw += part.text

    headlines = []
    for line in raw.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        # Only accept lines that begin with a number — skips preamble/closing sentences
        if not re.match(r'^[\d]+[.\)\-]', line):
            continue
        clean = re.sub(r'^[\d]+[.\)\-]\s*', '', line)
        clean = re.sub(r'^\*+\s*',          '', clean).strip()
        if clean and len(clean) > 10:
            headlines.append(clean)

    return headlines[:n], raw.strip()


# ── Modes ──────────────────────────────────────────────────────────────────────

def _search(query: str) -> str:
    """Default search — Gemini grounded with bounded timeout, DDG fallback."""
    structured = search_web_structured(query, mode="search")
    if structured["provider"] == "gemini" and structured.get("answer"):
        return structured["answer"]
    if structured["error"] == RATE_LIMIT_MESSAGE:
        return RATE_LIMIT_MESSAGE
    if structured["results"]:
        return _format_ddg(query, structured["results"])
    if structured.get("error"):
        return f"No results found for: {query} ({structured['error']})"
    return f"No results found for: {query}"


def search_web_structured(
    query: str,
    *,
    mode: str = "search",
    max_results: int = 6,
    timeout_sec: float = 6.0,
) -> dict:
    """Execute ordered fallback web search returning canonicalized results."""
    errors: list[str] = []
    if mode == "news":
        raw_news = _run_bounded(
            lambda: _ddg_news(query, max_results=max_results),
            timeout=timeout_sec,
            label="DDG news",
        )
        if raw_news:
            norm = normalize_search_results(query, raw_news, provider="ddg_news")
            if norm["results"]:
                norm["sources_markdown"] = format_verifiable_sources(norm["results"])
                norm["answer"] = _format_news(query, norm["results"])
                return norm

    if mode in {"search", "research", "price", "news"}:
        if not _gemini_available():
            return _rate_limited_result(query)
        gem_box = _run_bounded(
            lambda: _gemini_search_with_sources(query),
            timeout=timeout_sec,
            label=f"Gemini {mode}",
        )
        if gem_box is not None:
            text, sources = gem_box
            sources_md = format_verifiable_sources(sources)
            answer = f"{text}\n\n{sources_md}" if sources_md else text
            return {
                "query": query,
                "provider": "gemini",
                "results": sources,
                "answer": answer,
                "sources_markdown": sources_md,
                "error": "",
            }
        if not _gemini_available():
            return _rate_limited_result(query)
        errors.append("gemini unavailable or timed out")

    raw_ddg = _run_bounded(
        lambda: _ddg_search(query, max_results=max_results),
        timeout=timeout_sec,
        label="DDG text",
    )
    if raw_ddg:
        norm = normalize_search_results(query, raw_ddg, provider="ddg")
        norm["sources_markdown"] = format_verifiable_sources(norm["results"])
        norm["answer"] = _format_ddg(query, norm["results"])
        return norm

    errors.append("ddg returned no results or failed")
    return {
        "query": query,
        "provider": "none",
        "results": [],
        "answer": "",
        "sources_markdown": "",
        "error": "; ".join(errors),
    }


def _news(query: str) -> str:
    """
    DDG first, Gemini as backup.

    The old version raced both backends in parallel and kept the first answer.
    That burned one google_search grounding call on *every* news request —
    including the startup briefing — even when DDG had already won the race.
    Grounding has a small quota, so it ran dry after a handful of launches and
    then 429'd for everything else (research/compare), which are the modes that
    actually need a synthesised answer.

    DDG news returns in well under a second and gives raw headlines, which is
    exactly what the briefing wants, so it goes first and Gemini is only touched
    when DDG comes back empty.
    """
    gemini_query = f"latest news today: {query}" if query else "top world news today"
    ddg_query    = query if query else "world news today"

    def _ddg_attempt() -> str:
        return _format_news(ddg_query, _ddg_news(ddg_query, max_results=8))

    text = _run_bounded(_ddg_attempt, timeout=5.0, label="DDG news")
    if text and len(text) > 60 and not text.startswith("No news found"):
        return text

    text = _run_bounded(
        lambda: _gemini_search(gemini_query), timeout=6.0, label="Gemini news"
    )
    if text and len(text) > 60:
        return text

    return f"No news found for: {query}"


def _research(query: str, *, timeout_sec: float = 6.0) -> str:
    """
    Deep dive — asks Gemini for a comprehensive answer with context.
    Falls back to a wider DDG fetch.
    """
    research_query = (
        f"Comprehensive, detailed explanation of: {query}. "
        "Include background context, key facts, current state, and important nuances."
    )
    text = _run_bounded(
        lambda: _gemini_search(research_query),
        timeout=timeout_sec,
        label="Gemini research",
    )
    if text:
        return text
    if not _gemini_available():
        return RATE_LIMIT_MESSAGE
    results = _run_bounded(
        lambda: _ddg_search(query, max_results=10),
        timeout=timeout_sec,
        label="DDG research",
    ) or []
    return _format_ddg(query, results)


def _price(query: str, *, timeout_sec: float = 6.0) -> str:
    """Product price lookup — searches for current market prices."""
    price_query = f"current price of {query} — how much does it cost today"
    text = _run_bounded(
        lambda: _gemini_search(price_query),
        timeout=timeout_sec,
        label="Gemini price",
    )
    if text:
        return text
    if not _gemini_available():
        return RATE_LIMIT_MESSAGE
    results = _run_bounded(
        lambda: _ddg_search(f"{query} price buy", max_results=6),
        timeout=timeout_sec,
        label="DDG price",
    ) or []
    return _format_ddg(query, results)


def _compare(items: list[str], aspect: str, *, timeout_sec: float = 6.0) -> str:
    query = (
        f"Compare {', '.join(items)} in terms of {aspect}. "
        "Give specific facts and data."
    )
    text = _run_bounded(
        lambda: _gemini_search(query),
        timeout=timeout_sec,
        label="Gemini compare",
    )
    if text:
        return text
    if not _gemini_available():
        return RATE_LIMIT_MESSAGE

    all_results: dict[str, list] = {}
    for item in items:
        all_results[item] = _run_bounded(
            lambda it=item: _ddg_search(f"{it} {aspect}", max_results=3),
            timeout=timeout_sec,
            label=f"DDG compare {item}",
        ) or []

    lines = [f"Comparison — {aspect.upper()}", "─" * 40]
    collected: list[dict] = []
    for item in items:
        lines.append(f"\n▸ {item}")
        norm_item = normalize_search_results(item, all_results.get(item, []), provider="ddg")["results"]
        for r in norm_item[:2]:
            collected.append(r)
            if r.get("snippet"):
                lines.append(f"  • {r['snippet']}")
    sources_md = format_verifiable_sources(collected)
    if sources_md:
        lines.append("")
        lines.append(sources_md)
    return "\n".join(lines)


# ── Public entry point ─────────────────────────────────────────────────────────

def web_search(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    query  = params.get("query", "").strip()
    mode   = params.get("mode",  "search").lower().strip()
    items  = params.get("items", [])
    aspect = params.get("aspect", "general").strip() or "general"
    timeout_sec = max(0.05, min(30.0, float(params.get("timeout", 6.0))))

    if not query and not items:
        return "Please provide a search query."

    if items and mode not in ("compare",):
        mode = "compare"

    if player:
        player.write_log(f"[Search:{mode}] {query or ', '.join(items)}")

    print(f"[WebSearch] 🔍 mode={mode!r}  query={query!r}")

    try:
        if params.get("structured") and mode != "compare":
            return json.dumps(
                search_web_structured(
                    query,
                    mode=mode,
                    max_results=int(params.get("max_results", 6)),
                    timeout_sec=timeout_sec,
                ),
                ensure_ascii=False,
            )
        if mode == "compare" and items:
            return _compare(items, aspect, timeout_sec=timeout_sec)
        if mode == "news":
            return _news(query)
        if mode == "research":
            return _research(query, timeout_sec=timeout_sec)
        if mode == "images":
            return _images(query)
        if mode == "price":
            return _price(query, timeout_sec=timeout_sec)
        return _search(query)

    except Exception as e:
        print(f"[WebSearch] ❌ All backends failed: {e}")
        return f"Search failed: {e}"
