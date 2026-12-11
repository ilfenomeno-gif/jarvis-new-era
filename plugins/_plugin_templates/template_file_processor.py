"""Template: file processor for CSV, JSON and PDF text.

Plugins cannot open files, so the caller passes the file ``content`` as a string. PDF support is best effort:
it extracts the text operators of uncompressed streams.
"""
import csv
import json
import re
import statistics

PLUGIN = {
    "name": "@@NAME@@",
    "description": "@@DESCRIPTION@@",
    "version": "@@VERSION@@",
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "content": {"type": "STRING", "description": "Text content of the file."},
            "format": {"type": "STRING", "description": "csv, json, pdf, text or auto (default)."},
            "operation": {"type": "STRING", "description": "summary (default), head or stats."},
            "limit": {"type": "INTEGER", "description": "Rows/items to show for head (default 5)."},
        },
    },
}

MAX_CHARS = 3000
SAMPLE = {
    "csv": "name,qty\nbolt,3\nnut,5\n",
    "json": '[{"name": "bolt", "qty": 3}]',
    "pdf": "BT (Hello) Tj ET",
}


def _detect(content):
    stripped = content.lstrip()
    if stripped.startswith("%PDF") or ") Tj" in content[:2000]:
        return "pdf"
    if stripped.startswith(("{", "[")):
        return "json"
    first = stripped.splitlines()[0] if stripped else ""
    return "csv" if "," in first else "text"


def _number(value):
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


def _csv_report(content, operation, limit):
    rows = list(csv.reader(content.splitlines()))
    if not rows:
        return "Error: empty CSV."
    header, body = rows[0], rows[1:]
    if operation == "head":
        return "\n".join(", ".join(r) for r in rows[: limit + 1])
    if operation == "stats":
        lines = []
        for idx, name in enumerate(header):
            nums = [n for r in body if idx < len(r) and (n := _number(r[idx])) is not None]
            if nums:
                lines.append(f"{name}: n={len(nums)} min={min(nums)} max={max(nums)} mean={round(statistics.fmean(nums), 3)}")
        return "\n".join(lines) or "No numeric columns."
    return f"CSV: {len(body)} rows, {len(header)} columns: {', '.join(header)}"


def _json_report(content, operation, limit):
    try:
        data = json.loads(content)
    except ValueError as exc:
        return f"Error: invalid JSON ({exc})."
    if operation == "head" and isinstance(data, list):
        return json.dumps(data[:limit], ensure_ascii=False)
    if isinstance(data, dict):
        return f"JSON object with {len(data)} keys: {', '.join(list(data)[:20])}"
    if isinstance(data, list):
        return f"JSON array with {len(data)} items"
    return f"JSON value: {data!r}"


def _pdf_text(content):
    return " ".join(re.findall(r"\(((?:[^()\\]|\\.)*)\)\s*Tj", content))


def _report(content, kind, operation, limit):
    if kind == "csv":
        return _csv_report(content, operation, limit)
    if kind == "json":
        return _json_report(content, operation, limit)
    if kind == "pdf":
        text = _pdf_text(content)
        return f"PDF text ({len(text)} chars): {text[:1500]}" if text else "Error: no extractable PDF text (compressed or scanned)."
    return f"Text: {len(content.splitlines())} lines, {len(content.split())} words"


def run(parameters):
    parameters = parameters or {}
    if parameters.get("selftest"):
        for kind, sample in SAMPLE.items():
            out = _report(sample, kind, "summary", 5)
            if out.startswith("Error"):
                return out
        return "OK: selftest passed"
    content = str(parameters.get("content", ""))
    if not content.strip():
        return "Error: pass the file text in 'content'."
    kind = str(parameters.get("format", "auto")).lower()
    if kind == "auto":
        kind = _detect(content)
    try:
        limit = max(1, min(int(parameters.get("limit", 5)), 100))
    except (TypeError, ValueError):
        limit = 5
    return _report(content, kind, str(parameters.get("operation", "summary")).lower(), limit)[:MAX_CHARS]
