"""Template: data transformer (cleaning, de-duplication, sorting, aggregation of JSON records)."""
import json
import statistics

PLUGIN = {
    "name": "@@NAME@@",
    "description": "@@DESCRIPTION@@",
    "version": "@@VERSION@@",
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "data": {"type": "STRING", "description": "JSON array of records (objects)."},
            "operation": {"type": "STRING", "description": "clean, dedupe, sort or aggregate."},
            "key": {"type": "STRING", "description": "Field to sort by or group by."},
            "value_key": {"type": "STRING", "description": "Numeric field to aggregate."},
            "agg": {"type": "STRING", "description": "sum, avg, min, max or count (default sum)."},
        },
    },
}

MAX_CHARS = 3000
SAMPLE = [{"city": " Roma ", "n": "3"}, {"city": "Roma", "n": 5}, {"city": None, "n": 1}]


def _clean(records):
    out = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        row = {}
        for k, v in rec.items():
            if isinstance(v, str):
                v = v.strip()
                try:
                    v = int(v) if v.lstrip("-").isdigit() else float(v)
                except ValueError:
                    pass
            if v not in (None, ""):
                row[k] = v
        if row:
            out.append(row)
    return out


def _dedupe(records):
    seen, out = set(), []
    for rec in records:
        marker = json.dumps(rec, sort_keys=True, default=str)
        if marker not in seen:
            seen.add(marker)
            out.append(rec)
    return out


def _aggregate(records, key, value_key, agg):
    groups = {}
    for rec in records:
        groups.setdefault(rec.get(key, "(none)") if key else "all", []).append(rec.get(value_key))
    result = {}
    for group, values in groups.items():
        nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if agg == "count":
            result[str(group)] = len(values)
        elif nums:
            result[str(group)] = {"sum": sum, "min": min, "max": max, "avg": statistics.fmean}.get(agg, sum)(nums)
    return result


def _transform(records, operation, key, value_key, agg):
    if operation == "clean":
        return _clean(records)
    if operation == "dedupe":
        return _dedupe(records)
    if operation == "sort":
        if not key:
            return "Error: 'key' is required to sort."
        return sorted(records, key=lambda r: (r.get(key) is None, str(r.get(key))))
    if operation == "aggregate":
        if agg != "count" and not value_key:
            return "Error: 'value_key' is required to aggregate."
        return _aggregate(_clean(records), key, value_key, agg)
    return f"Error: unknown operation '{operation}'."


def run(parameters):
    parameters = parameters or {}
    if parameters.get("selftest"):
        result = _transform(SAMPLE, "aggregate", "city", "n", "sum")
        return "OK: selftest passed" if result.get("Roma") == 8 else f"Error: selftest produced {result}"
    raw = parameters.get("data")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            return f"Error: 'data' is not valid JSON ({exc})."
    if not isinstance(raw, list):
        return "Error: 'data' must be a JSON array of records."
    result = _transform(raw, str(parameters.get("operation", "clean")).lower(), str(parameters.get("key", "")),
                        str(parameters.get("value_key", "")), str(parameters.get("agg", "sum")).lower())
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)[:MAX_CHARS]
