"""Five complex plugins, one per Plugin Factory category, written the way Jarvis writes them.

``python -m tests.plugin_examples_catalog`` creates each one through ``self_extension.create_plugin`` in a throw-away
workspace, prints input / sha256 / smoke output / final state / time, and archives the sources in the (git-ignored)
``tests/manual_plugin_examples/`` folder. ``tests/test_plugin_examples.py`` runs the same catalog as regression tests.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

ARCHIVE_DIR = Path(__file__).resolve().parent / "manual_plugin_examples"

CRYPTO_PRICE = r'''import json
import re
import urllib.error
import urllib.parse
import urllib.request

PLUGIN = {
    "name": "crypto_price_plugin",
    "description": "Current price of a cryptocurrency (BTC, ETH, SOL...) from the CoinGecko API.",
    "version": "1.0",
    "allowed_hosts": ["api.coingecko.com"],
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "coin": {"type": "STRING", "description": "CoinGecko id or ticker: bitcoin (default), ethereum, solana, btc, eth, sol."},
            "currency": {"type": "STRING", "description": "Quote currency, e.g. usd (default), eur."},
            "dry_run": {"type": "BOOLEAN", "description": "Only build and return the request URL."},
        },
    },
}

BASE_URL = "https://api.coingecko.com/api/v3/simple/price"
ALIASES = {"btc": "bitcoin", "eth": "ethereum", "sol": "solana"}
MAX_ATTEMPTS = 3
TIMEOUT_SEC = 3
_COIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")
_CURRENCY_RE = re.compile(r"^[a-z]{3,5}$")


def build_url(coin, currency):
    coin = ALIASES.get(str(coin or "bitcoin").strip().lower(), str(coin or "bitcoin").strip().lower())
    currency = str(currency or "usd").strip().lower()
    if not _COIN_RE.match(coin):
        return "", f"invalid coin '{coin[:30]}'"
    if not _CURRENCY_RE.match(currency):
        return "", f"invalid currency '{currency[:10]}'"
    query = urllib.parse.urlencode({"ids": coin, "vs_currencies": currency})
    return f"{BASE_URL}?{query}", ""


def _fetch(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Jarvis-plugin"})
    failure = "no attempt made"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as response:
                return response.read(200000).decode("utf-8", "replace"), ""
        except urllib.error.HTTPError as exc:
            failure = f"HTTP {exc.code} {exc.reason}".strip()
            if exc.code != 429:
                return "", failure
            failure += f" (rate limited, gave up after {attempt} attempts)"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failure = f"network error: {type(exc).__name__}"
    return "", failure


def run(parameters):
    parameters = parameters or {}
    url, problem = build_url(parameters.get("coin"), parameters.get("currency"))
    if problem:
        return f"Error: {problem}"
    if parameters.get("selftest"):
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        ok = parsed.netloc == "api.coingecko.com" and query == {"ids": ["bitcoin"], "vs_currencies": ["usd"]}
        return "OK: selftest passed" if ok else f"Error: unexpected URL {url}"
    if parameters.get("dry_run"):
        return url
    body, failure = _fetch(url)
    if failure:
        return f"Error: {failure}"
    try:
        data = json.loads(body)
    except ValueError:
        return "Error: CoinGecko returned a response that is not JSON"
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    coin, currency = query["ids"][0], query["vs_currencies"][0]
    price = data.get(coin, {}).get(currency) if isinstance(data, dict) else None
    if price is None:
        return f"Error: CoinGecko has no {currency.upper()} price for '{coin}'"
    return f"{coin} = {price} {currency.upper()}"
'''

CSV_ANALYZER = r'''import csv
import math
import statistics

PLUGIN = {
    "name": "csv_analyzer_plugin",
    "description": "Analyses CSV text: row/column summary, numeric statistics, or the first rows.",
    "version": "1.0",
    "example": {"content": "nome,qty\nbolt,3\nnut,5", "operation": "summary"},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "content": {"type": "STRING", "description": "The CSV text (first line is the header)."},
            "operation": {"type": "STRING", "description": "summary (default), stats or head."},
            "limit": {"type": "INTEGER", "description": "head: rows to show (default 5)."},
        },
    },
}

MAX_CHARS = 1000000


def _parse(content):
    lines = [line for line in str(content or "").strip().splitlines() if line.strip()]
    if not lines:
        return [], [], "the CSV is empty"
    try:
        delimiter = csv.Sniffer().sniff(lines[0], delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    rows = list(csv.reader(lines, delimiter=delimiter))
    return [cell.strip() for cell in rows[0]], rows[1:], ""


def _number(text):
    try:
        value = float(text.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _numeric_columns(header, body):
    columns = {}
    for index, name in enumerate(header):
        cells = [row[index].strip() for row in body if index < len(row) and row[index].strip()]
        values = [_number(cell) for cell in cells]
        if cells and all(v is not None for v in values):
            columns[name] = values
    return columns


def _fmt(value):
    return str(int(value)) if float(value).is_integer() else f"{value:.4g}"


def run(parameters):
    parameters = parameters or {}
    content = str(parameters.get("content") or "")
    if len(content) > MAX_CHARS:
        return f"Error: CSV is larger than {MAX_CHARS} characters"
    operation = str(parameters.get("operation") or "summary").strip().lower()
    header, body, problem = _parse(content)
    if problem:
        return f"Error: {problem}"
    if operation == "summary":
        numeric = list(_numeric_columns(header, body))
        return f"rows={len(body)} columns={len(header)} ({', '.join(header)}); numeric: {', '.join(numeric) or 'none'}"
    if operation == "stats":
        columns = _numeric_columns(header, body)
        if not columns:
            return "Error: no numeric column to compute statistics on"
        return "\n".join(
            f"{name}: count={len(v)} min={_fmt(min(v))} max={_fmt(max(v))} sum={_fmt(sum(v))} "
            f"mean={_fmt(statistics.fmean(v))} median={_fmt(statistics.median(v))}"
            for name, v in columns.items())
    if operation == "head":
        try:
            limit = max(1, min(100, int(parameters.get("limit") or 5)))
        except (TypeError, ValueError):
            limit = 5
        return "\n".join(", ".join(f"{h}={c.strip()}" for h, c in zip(header, row)) for row in body[:limit]) or "(no rows)"
    return f"Error: unknown operation '{operation}' (use summary, stats or head)"
'''

JSON_CLEANER = r'''import json
import re

PLUGIN = {
    "name": "json_cleaner_plugin",
    "description": "Cleans a JSON array: trims strings, casts numeric strings, removes duplicates, sorts.",
    "version": "1.0",
    "example": {"data": "[{\"id\": \" 2 \", \"name\": \" Bob \"}, {\"id\": 1, \"name\": \"Alice\"}, {\"id\": \"2\", \"name\": \"Bob\"}]", "operation": "clean"},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "data": {"type": "STRING", "description": "JSON array text."},
            "operation": {"type": "STRING", "description": "clean (trim + cast + dedupe, default), dedupe or sort."},
            "key": {"type": "STRING", "description": "sort: field of the records to sort by."},
        },
    },
}

MAX_CHARS = 1000000
_INT_RE = re.compile(r"^[+-]?\d{1,15}$")
_FLOAT_RE = re.compile(r"^[+-]?\d{1,15}\.\d{1,15}$")


def _normalise(value):
    if isinstance(value, str):
        text = value.strip()
        if _INT_RE.match(text):
            return int(text)
        if _FLOAT_RE.match(text):
            return float(text)
        return text
    if isinstance(value, dict):
        return {str(k).strip(): _normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalise(v) for v in value]
    return value


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _dedupe(items):
    seen, out = set(), []
    for item in items:
        marker = _canonical(item)
        if marker not in seen:
            seen.add(marker)
            out.append(item)
    return out


def _rank(value):
    if value is None:
        return (3, 0, "")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (0, value, "")
    if isinstance(value, str):
        return (1, 0, value.lower())
    return (2, 0, _canonical(value))


def run(parameters):
    parameters = parameters or {}
    raw = str(parameters.get("data") or "")
    if len(raw) > MAX_CHARS:
        return f"Error: data is larger than {MAX_CHARS} characters"
    try:
        items = json.loads(raw)
    except ValueError as exc:
        return f"Error: data is not valid JSON ({exc})"
    if not isinstance(items, list):
        return "Error: data must be a JSON array"
    operation = str(parameters.get("operation") or "clean").strip().lower()
    try:
        if operation == "clean":
            result = _dedupe([_normalise(i) for i in items])
        elif operation == "dedupe":
            result = _dedupe(items)
        elif operation == "sort":
            key = str(parameters.get("key") or "").strip()
            if key:
                result = sorted(items, key=lambda i: _rank(i.get(key) if isinstance(i, dict) else None))
            else:
                result = sorted(items, key=_rank)
        else:
            return f"Error: unknown operation '{operation}' (use clean, dedupe or sort)"
    except RecursionError:
        return "Error: data is nested too deeply"
    return json.dumps(result, ensure_ascii=False)
'''

HEALTH_CHECK = r'''PLUGIN = {
    "name": "health_check_plugin",
    "description": "Reports CPU, RAM, disk and network health of this computer from the host snapshot.",
    "version": "1.0",
    "host_info": True,
    "example": {"metric": "all"},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "metric": {"type": "STRING", "description": "cpu, ram, disk or all (default)."},
        },
    },
}

WARN_PERCENT = 90


def _line(label, percent, detail):
    flag = " [WARNING]" if isinstance(percent, (int, float)) and percent >= WARN_PERCENT else ""
    return f"{label} {percent}% - {detail}{flag}"


def _report(system, metric):
    if system.get("error"):
        return f"Error: system metrics unavailable ({system['error']})"
    parts = {
        "cpu": _line("CPU", system.get("cpu_percent"), f"{system.get('cpu_count')} logical cores"),
        "ram": _line("RAM", system.get("ram_percent"),
                     f"{system.get('ram_available_gb')} of {system.get('ram_total_gb')} GB free"),
        "disk": _line("Disk", system.get("disk_percent"),
                      f"{system.get('disk_free_gb')} of {system.get('disk_total_gb')} GB free"),
    }
    required = {"cpu": ("cpu_percent",), "ram": ("ram_percent",), "disk": ("disk_percent",)}
    wanted = list(parts) if metric == "all" else [metric] if metric in parts else []
    if not wanted:
        return f"Error: unknown metric '{metric}' (use cpu, ram, disk or all)"
    missing = [key for name in wanted for key in required[name] if system.get(key) is None]
    if missing:
        return f"Error: the host snapshot has no {', '.join(missing)}"
    return "; ".join(parts[name] for name in wanted)


def run(parameters):
    parameters = parameters or {}
    system = parameters.get("_system")
    if not isinstance(system, dict):
        return "Error: no host snapshot was provided"
    return _report(system, str(parameters.get("metric") or "all").strip().lower())
'''

HEADLINE_SCRAPER = r'''import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

PLUGIN = {
    "name": "headline_scraper_plugin",
    "description": "Extracts the h1 and h2 headlines of a web page (HTML given inline or fetched from a URL).",
    "version": "1.0",
    "allowed_hosts": ["*"],
    "example": {"html": "<html><body><h1>Main <b>title</b></h1><p>x</p><h2>Second</h2><h3>skip</h3></body></html>", "limit": 5},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "url": {"type": "STRING", "description": "http(s) page to read."},
            "html": {"type": "STRING", "description": "HTML text to parse instead of fetching a URL."},
            "limit": {"type": "INTEGER", "description": "Maximum headlines (default 10)."},
        },
    },
}

TIMEOUT_SEC = 8
MAX_BYTES = 500000
_PRIVATE_HOSTS = ("localhost", "127.", "10.", "192.168.", "169.254.", "0.") + tuple(f"172.{n}." for n in range(16, 32))


class _Headlines(HTMLParser):
    def reset(self):  # HTMLParser calls reset() when it is built, so the state needs no dunder constructor
        super().reset()
        self.items = []
        self._open = ""
        self._buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2") and not self._open:
            self._open = tag
            self._buffer = []

    def handle_data(self, data):
        if self._open:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if tag == self._open:
            text = " ".join("".join(self._buffer).split())
            if text:
                self.items.append((tag, text))
            self._open = ""


def _check_url(url):
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return "only http(s) URLs are allowed"
    if host.startswith(_PRIVATE_HOSTS) or host.endswith((".local", ".internal")) or ":" in host:
        return "private or local hosts are not allowed"
    return ""


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Jarvis-plugin"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as response:
            return response.read(MAX_BYTES).decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        return "", f"HTTP {exc.code} {exc.reason}".strip()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return "", f"network error: {type(exc).__name__}"


def run(parameters):
    parameters = parameters or {}
    try:
        limit = max(1, min(100, int(parameters.get("limit") or 10)))
    except (TypeError, ValueError):
        limit = 10
    html = str(parameters.get("html") or "")
    if not html:
        url = str(parameters.get("url") or "").strip()
        problem = _check_url(url)
        if problem:
            return f"Error: {problem}"
        html, failure = _download(url)
        if failure:
            return f"Error: {failure}"
    parser = _Headlines()
    parser.feed(html[:MAX_BYTES])
    parser.close()
    if not parser.items:
        return "(no h1/h2 headlines found)"
    return "\n".join(f"{tag}: {text}" for tag, text in parser.items[:limit])
'''

# name -> (category, description used for template choice / manifest, source)
CATALOG: dict[str, tuple[str, str, str]] = {
    "crypto_price_plugin": ("api_client", "REST API client for the CoinGecko price of BTC/ETH/SOL", CRYPTO_PRICE),
    "csv_analyzer_plugin": ("file_processor", "analyse a CSV file passed as text", CSV_ANALYZER),
    "json_cleaner_plugin": ("data_transformer", "clean, dedupe and sort a JSON array", JSON_CLEANER),
    "health_check_plugin": ("system_info", "report CPU, RAM and disk of the system", HEALTH_CHECK),
    "headline_scraper_plugin": ("web_scraper", "scrape the h1 and h2 headlines of a web page", HEADLINE_SCRAPER),
}


def sha256(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def archive(dest: Path = ARCHIVE_DIR) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (_category, _description, source) in CATALOG.items():
        path = dest / f"{name}.py"
        path.write_text(source, encoding="utf-8")
        paths.append(path)
    return paths


def main() -> int:
    from unittest import mock

    from core.plugin_loader import discover_plugins, set_active_registry
    from plugins import self_extension

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        with mock.patch.object(self_extension, "WORKSPACE", tmp / "workspace"), \
                mock.patch.dict("os.environ", {"JARVIS_HOME": str(tmp / "home")}):
            registry = discover_plugins(tmp / "plugins", {"core_tool"}, logger=lambda _m: None, cache_path=tmp / "c.json")
            set_active_registry(registry)
            rows = []
            try:
                for name, (category, description, source) in CATALOG.items():
                    started = time.perf_counter()
                    result = self_extension.create_plugin(name, description, source)
                    elapsed = time.perf_counter() - started
                    rows.append({"plugin": name, "category": category, "sha256": sha256(source),
                                 "status": result.get("status"), "ok": result.get("ok"),
                                 "seconds": round(elapsed, 2), "detail": result.get("error") or result.get("message", "")[:80]})
            finally:
                set_active_registry(None)
    archive()
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
