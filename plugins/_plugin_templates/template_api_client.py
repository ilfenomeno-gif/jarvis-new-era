"""Template: REST API client (timeout, bounded retries on 429/5xx, rate-limit report, host check).

Quoted "@@TOKEN@@" values are replaced by ``plugins._plugin_templates.render_template``.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

PLUGIN = {
    "name": "@@NAME@@",
    "description": "@@DESCRIPTION@@",
    "version": "@@VERSION@@",
    "requires_keys": "@@REQUIRES_KEYS@@",
    "allowed_hosts": "@@ALLOWED_HOSTS@@",
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "path": {"type": "STRING", "description": "Path appended to the API base URL."},
            "query": {"type": "STRING", "description": "Query parameters as JSON object or a=b&c=d."},
            "url": {"type": "STRING", "description": "Full http(s) URL, used only when the plugin has no fixed base URL."},
        },
    },
}

BASE_URL = "@@BASE_URL@@"
API_KEY_NAME = "@@API_KEY_NAME@@"
API_KEY_PARAM = "@@API_KEY_PARAM@@"
MAX_ATTEMPTS = 3
TIMEOUT_SEC = 6
MAX_CHARS = 3000
RETRYABLE = (429, 500, 502, 503, 504)
_PRIVATE_HOSTS = ("localhost", "127.", "10.", "192.168.", "169.254.", "0.") + tuple(f"172.{n}." for n in range(16, 32))


def _query_dict(raw):
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except ValueError:
        pass
    return dict(urllib.parse.parse_qsl(text))


def _check_endpoint(base):
    parsed = urllib.parse.urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return "only http(s) URLs are allowed"
    if host.startswith(_PRIVATE_HOSTS) or host.endswith((".local", ".internal")) or ":" in host:
        return "private or local hosts are not allowed"
    return ""


def _request(base, query, headers):
    url = base + ("?" + urllib.parse.urlencode(query) if query else "")
    req = urllib.request.Request(url, headers=headers)
    failure = "no attempt made"
    attempt = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
                return resp.read(1000000).decode("utf-8", "replace"), ""
        except urllib.error.HTTPError as exc:
            failure = f"HTTP {exc.code} {exc.reason}".strip()
            if exc.code == 429:
                failure += f" (rate limited, Retry-After: {exc.headers.get('Retry-After', 'unknown')})"
            if exc.code not in RETRYABLE:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failure = f"network error: {type(exc).__name__}"
    return "", failure + (f" (after {attempt} attempts)" if attempt > 1 else "")


def run(parameters):
    parameters = parameters or {}
    base = BASE_URL or str(parameters.get("url", "")).strip()
    if parameters.get("selftest"):
        problem = _check_endpoint(base) if base else ""
        return f"Error: {problem}" if problem else "OK: selftest passed"
    if not base:
        return "Error: specify 'url' (this plugin has no fixed base URL)."
    path = str(parameters.get("path", "")).strip()
    if path:
        base = base.rstrip("/") + "/" + path.lstrip("/")
    problem = _check_endpoint(base)
    if problem:
        return f"Error: {problem}."
    query = _query_dict(parameters.get("query"))
    headers = {"Accept": "application/json", "User-Agent": "Jarvis-plugin"}
    if API_KEY_NAME:
        key = (parameters.get("_config") or {}).get(API_KEY_NAME)
        if not key:
            return f"Error: missing API key {API_KEY_NAME}."
        if API_KEY_PARAM:
            query[API_KEY_PARAM] = key
        else:
            headers["Authorization"] = f"Bearer {key}"
    body, failure = _request(base, query, headers)
    if failure:
        return f"Error: {failure}"
    try:
        body = json.dumps(json.loads(body), ensure_ascii=False)
    except ValueError:
        pass
    return body[:MAX_CHARS]
