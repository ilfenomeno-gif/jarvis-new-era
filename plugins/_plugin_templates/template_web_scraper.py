"""Template: web scraper. Uses BeautifulSoup when the plugin declares it, otherwise the stdlib html.parser."""
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

PLUGIN = {
    "name": "@@NAME@@",
    "description": "@@DESCRIPTION@@",
    "version": "@@VERSION@@",
    "dependencies": "@@DEPENDENCIES@@",
    "allowed_hosts": "@@ALLOWED_HOSTS@@",
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "url": {"type": "STRING", "description": "http(s) page to scrape."},
            "mode": {"type": "STRING", "description": "text (default), links or title."},
            "limit": {"type": "INTEGER", "description": "Maximum links/characters (default 20 links, 2000 chars)."},
        },
    },
}

TIMEOUT_SEC = 8
MAX_BYTES = 500000
SAMPLE_HTML = "<html><head><title>T</title></head><body><p>Hello</p><a href='/x'>link</a><script>1</script></body></html>"
_PRIVATE_HOSTS = ("localhost", "127.", "10.", "192.168.", "169.254.", "0.") + tuple(f"172.{n}." for n in range(16, 32))


class _Collector(HTMLParser):
    def reset(self):  # HTMLParser calls reset() from its constructor, so state is initialised without dunder methods
        super().reset()
        self.title = ""
        self.text = []
        self.links = []
        self._tag = ""
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        self._tag = tag
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        self._tag = ""

    def handle_data(self, data):
        if self._skip or not data.strip():
            return
        if self._tag == "title":
            self.title += data.strip()
        else:
            self.text.append(data.strip())


def _extract_stdlib(html):
    parser = _Collector()
    parser.feed(html)
    return parser.title, " ".join(parser.text), parser.links


_extract_bs4 = None
# BS4-BEGIN
from bs4 import BeautifulSoup


def _bs4_impl(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    return title, soup.get_text(" ", strip=True), [a["href"] for a in soup.find_all("a", href=True)]


_extract_bs4 = _bs4_impl
# BS4-END


def _extract(html):
    return _extract_bs4(html) if _extract_bs4 else _extract_stdlib(html)


def _check_url(url):
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return "only http(s) URLs are allowed"
    if host.startswith(_PRIVATE_HOSTS) or host.endswith((".local", ".internal")) or ":" in host:
        return "private or local hosts are not allowed"
    return ""


def _render(html, mode, limit, base):
    title, text, links = _extract(html)
    if mode == "title":
        return title or "(no title)"
    if mode == "links":
        absolute = [urllib.parse.urljoin(base, href) for href in links]
        return "\n".join(absolute[: limit or 20]) or "(no links)"
    return (f"{title}\n" if title else "") + text[: limit or 2000]


def run(parameters):
    parameters = parameters or {}
    if parameters.get("selftest"):
        title, text, links = _extract(SAMPLE_HTML)
        ok = title == "T" and "Hello" in text and links == ["/x"]
        return "OK: selftest passed" if ok else f"Error: selftest produced {title!r} {text!r} {links!r}"
    url = str(parameters.get("url", "")).strip()
    problem = _check_url(url)
    if problem:
        return f"Error: {problem}."
    try:
        limit = int(parameters.get("limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    req = urllib.request.Request(url, headers={"User-Agent": "Jarvis-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            html = resp.read(MAX_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return f"Error: HTTP {exc.code}."
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return f"Error: network error ({type(exc).__name__})."
    return _render(html, str(parameters.get("mode", "text")).lower(), limit, url)
