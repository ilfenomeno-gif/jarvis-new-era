"""Subprocess worker for the plugin sandbox. Not imported by the assistant.

Reads one JSON request from stdin, imports the plugin file BY PATH in THIS
throwaway process, calls run(parameters), and writes one JSON envelope to
stdout. Any exception becomes {"ok": false, "error": ...}. The parent never
imports the plugin — that is the isolation.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _ensure_sys_path(project_root: str | Path | None = None) -> None:
    root = str(Path(project_root).resolve()) if project_root else str(_PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def _load(path: str):
    spec = importlib.util.spec_from_file_location("sandboxed_plugin", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load plugin module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    raw = sys.stdin.read()
    try:
        request = json.loads(raw)
        _ensure_sys_path(request.get("project_root"))
        from core.guardrails import install_subprocess_guards

        install_subprocess_guards()
        if request.get("restricted"):
            from core.plugin_runtime_guard import install as install_runtime_guard

            install_runtime_guard(request.get("project_root") or _PROJECT_ROOT, request["plugin_file"],
                                  request.get("allowed_hosts"))
        module = _load(request["plugin_file"])
        run = getattr(module, "run", None)
        if not callable(run):
            raise RuntimeError("plugin has no callable run()")
        result = run(request.get("parameters") or {})
        envelope = {"ok": True, "result": result if isinstance(result, str) else str(result)}
    except Exception as exc:  # noqa: BLE001 — the envelope is the error channel
        envelope = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    sys.stdout.write(json.dumps(envelope, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
