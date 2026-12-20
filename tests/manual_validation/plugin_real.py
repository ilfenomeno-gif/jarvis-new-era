"""Manual validation of the Plugin Factory P1 features through the REAL self_extension tool, sandbox and loader.

Run from the repo root:  .venv\\Scripts\\python.exe tests\\manual_validation\\plugin_real.py
It works on the real ``plugins/auto_generated`` folder (needed so one plugin can import another inside the sandbox),
so the folder and the audit log are backed up first and restored at the end, whatever happens.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.plugin_loader import discover_plugins, set_active_registry  # noqa: E402
from plugins import self_extension  # noqa: E402

AUTO = ROOT / "plugins" / "auto_generated"
AUDIT = ROOT / "workspace" / ".audit"
DOCS = ROOT / "docs" / "auto_generated_plugins.md"


def act(**params) -> dict:
    return json.loads(self_extension.run(params))


def plugin(name: str, body: str, extra: str = "") -> str:
    return (f'PLUGIN = {{"name": "{name}", "description": "validation probe {name}", "version": "1.0.0", {extra}'
            '"parameters": {"type": "OBJECT", "properties": {"mode": {"type": "STRING"}, '
            '"host": {"type": "STRING"}}}}\n\n\n' + body)


def timed(fn):
    t0 = time.perf_counter()
    out = fn()
    return out, round(time.perf_counter() - t0, 2)


def trimmed(result: dict) -> dict:
    return {k: (v[:220] if isinstance(v, str) else v) for k, v in result.items() if k not in ("parameters",)}


def test1_crash() -> dict:
    code = plugin("crash_test", 'def run(parameters):\n    if parameters.get("mode") == "crash":\n'
                  '        raise ValueError("test")\n    return "ok"\n')
    created, t_create = timed(lambda: act(action="create_plugin", plugin_name="crash_test", description="d", code=code))
    calls = [trimmed(act(action="call_plugin", plugin_name="crash_test", arguments_json='{"mode": "crash"}'))
             for _ in range(3)]
    after = trimmed(act(action="call_plugin", plugin_name="crash_test", arguments_json="{}"))
    listed = [p for p in act(action="list")["plugins"] if p["name"] == "crash_test"]
    return {"create": trimmed(created), "create_s": t_create, "calls": calls, "fourth_call": after, "listed": listed}


def test2_dependents() -> dict:
    b = plugin("dependent_b", 'def run(parameters):\n    return "b:" + str(parameters.get("mode", ""))\n')
    a = plugin("dependent_a", "from plugins.auto_generated import dependent_b\n\n\ndef run(parameters):\n"
               '    return "a+" + dependent_b.run(parameters)\n')
    out = {"create_b": trimmed(act(action="create_plugin", plugin_name="dependent_b", description="d", code=b))}
    out["create_a"] = trimmed(act(action="create_plugin", plugin_name="dependent_a", description="d", code=a))
    out["call_a"] = trimmed(act(action="call_plugin", plugin_name="dependent_a", arguments_json='{"mode": "x"}'))
    out["deprecate_b"] = trimmed(act(action="deprecate", plugin_name="dependent_b"))
    out["remove_b"] = trimmed(act(action="remove_plugin", plugin_name="dependent_b"))
    out["deprecate_b_force"] = trimmed(act(action="deprecate", plugin_name="dependent_b", force=True))
    out["call_a_after"] = trimmed(act(action="call_plugin", plugin_name="dependent_a", arguments_json='{"mode": "x"}'))
    out["status_a"] = [p["status"] for p in act(action="list")["plugins"] if p["name"] == "dependent_a"]
    return out


def test3_hosts() -> dict:
    body = ("import urllib.request\n\n\ndef run(parameters):\n    url = parameters.get('host') or 'https://api.example.com/'\n"
            "    try:\n        urllib.request.urlopen(url, timeout=4).read(10)\n"
            "    except Exception as exc:\n"
            "        text = str(exc) + ' ' + str(exc.args)\n"
            "        if 'runtime guard' in text:\n            return 'BLOCKED: ' + text[:110]\n"
            "        return 'PASSED_GUARD (network said ' + type(exc).__name__ + ')'\n"
            "    return 'PASSED_GUARD (got data)'\n")
    created = act(action="create_plugin", plugin_name="host_guard", description="d",
                  code=plugin("host_guard", body, '"allowed_hosts": ["api.example.com"], '))
    out = {"create": trimmed(created)}
    for label, url in {"listed host": "https://api.example.com/", "other host": "https://api.google.com/",
                       "ip literal": "http://8.8.8.8/", "loopback ollama": "http://127.0.0.1:11434/api/tags",
                       "subdomain exfil": "https://secret-data.api.example.com/"}.items():
        out[label] = act(action="call_plugin", plugin_name="host_guard",
                         arguments_json=json.dumps({"host": url})).get("result")
    out["manifest_hosts"] = [p["allowed_hosts"] for p in act(action="list")["plugins"] if p["name"] == "host_guard"]
    return out


def test4_retest() -> dict:
    broken = plugin("retest_probe", 'def run(parameters):\n    return "Error: HTTP 401 Unauthorized"\n',
                    '"example": {"mode": "x"}, ')
    out = {"create_broken": trimmed(act(action="create_plugin", plugin_name="retest_probe", description="d",
                                        code=broken))}
    draft = Path(out["create_broken"].get("draft_file", ""))
    out["draft_exists"] = draft.is_file()
    out["retest_unchanged"] = trimmed(act(action="retest", plugin_name="retest_probe"))
    if draft.is_file():
        draft.write_text(plugin("retest_probe", 'def run(parameters):\n    return "ok"\n', '"example": {"mode": "x"}, '),
                         encoding="utf-8")
    out["retest_after_fix"] = trimmed(act(action="retest", plugin_name="retest_probe"))
    out["call"] = trimmed(act(action="call_plugin", plugin_name="retest_probe", arguments_json="{}"))
    return out


def main() -> None:
    backup = Path(tempfile.mkdtemp())
    shutil.copytree(AUTO, backup / "auto")
    docs_before = DOCS.read_bytes() if DOCS.exists() else None
    audit_before = (AUDIT / "plugins.log").read_bytes() if (AUDIT / "plugins.log").exists() else None
    cache = Path(tempfile.mkdtemp()) / "cache.json"
    registry = discover_plugins(ROOT / "plugins", {"core_tool"}, logger=lambda _m: None, cache_path=cache)
    set_active_registry(registry)
    results = {}
    try:
        for name, fn in (("crash", test1_crash), ("dependents", test2_dependents), ("hosts", test3_hosts),
                         ("retest", test4_retest)):
            try:
                results[name] = fn()
            except Exception as exc:  # report, never hide, a harness failure
                results[name] = {"harness_error": f"{type(exc).__name__}: {exc}"}
    finally:
        set_active_registry(None)
        shutil.rmtree(AUTO)
        shutil.copytree(backup / "auto", AUTO)
        if docs_before is not None:
            DOCS.write_bytes(docs_before)
        if audit_before is not None:
            (AUDIT / "plugins.log").write_bytes(audit_before)
        shutil.rmtree(backup, ignore_errors=True)
    print(json.dumps(results, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
