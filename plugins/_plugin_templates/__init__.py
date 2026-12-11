"""Plugin templates: pick one from a free-text description and render it into guard-compliant plugin source.

Each ``template_<kind>.py`` is valid Python whose quoted ``"@@TOKEN@@"`` values are replaced by JSON literals, so the
rendered file is a plain plugin that still passes ``core.plugin_guard``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

TEMPLATE_DIR = Path(__file__).resolve().parent

# kind -> keywords (Italian and English). Order breaks ties: the more specific kinds come first.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "system_info": ("cpu", "ram", "memoria", "processore", "rete", "network", "sistema", "system", "disco", "batteria"),
    "web_scraper": ("scrap", "html", "sito", "pagina web", "web page", "website", "crawl", "estrai dal sito"),
    "file_processor": ("csv", "pdf", "file", "documento", "excel", "xlsx", "legg", "parse", "elabora"),
    "data_transformer": ("trasform", "transform", "aggreg", "pulisc", "clean", "dedup", "ordina", "sort", "normaliz",
                         "somma", "media"),
    "api_client": ("api", "rest", "meteo", "weather", "endpoint", "http", "json service", "servizio", "quotazion",
                   "prezzo", "price", "cambio", "exchange"),
}
DEFAULT_KIND = "api_client"
KINDS = tuple(KEYWORDS)
_TOKEN_RE = re.compile(r'"@@([A-Z_]+)@@"')
_BS4_RE = re.compile(r"^# BS4-BEGIN\n.*?^# BS4-END\n", re.S | re.M)


def choose_template(description: str) -> str:
    """The template kind whose keywords match ``description`` best (``api_client`` when nothing matches)."""
    text = (description or "").lower()
    scores = {kind: sum(1 for word in words if re.search(r"\b" + re.escape(word), text)) for kind, words in KEYWORDS.items()}
    best = max(scores.values(), default=0)
    if best == 0:
        return DEFAULT_KIND
    return next(kind for kind in KEYWORDS if scores[kind] == best)


def template_source(kind: str) -> str:
    if kind not in KEYWORDS:
        raise ValueError(f"unknown template '{kind}' (available: {', '.join(KINDS)})")
    return (TEMPLATE_DIR / f"template_{kind}.py").read_text(encoding="utf-8")


def render_template(kind: str, name: str, description: str, *, version: str = "1.0", base_url: str = "",
                    api_key_name: str = "", api_key_param: str = "", use_bs4: bool = False) -> str:
    """Return the plugin source of ``kind``; ``use_bs4`` keeps the BeautifulSoup branch of the scraper."""
    source = template_source(kind)
    if not use_bs4:
        source = _BS4_RE.sub("", source)
    host = (urlparse(base_url).hostname or "").lower() if base_url else ""
    values = {
        "NAME": name, "DESCRIPTION": " ".join(description.split()) or name, "VERSION": version,
        "REQUIRES_KEYS": [api_key_name] if api_key_name else [], "BASE_URL": base_url,
        # a fixed API talks to one host; a scraper (or an API without base URL) only knows its target at run time
        "ALLOWED_HOSTS": [host] if kind == "api_client" and host else ["*"],
        "API_KEY_NAME": api_key_name, "API_KEY_PARAM": api_key_param,
        "DEPENDENCIES": ["beautifulsoup4"] if use_bs4 else [],
    }

    def replace(match: re.Match) -> str:
        return json.dumps(values.get(match.group(1), ""), ensure_ascii=False)

    return _TOKEN_RE.sub(replace, source)
