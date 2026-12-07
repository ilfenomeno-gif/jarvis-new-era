"""Live latency harness: drives the real Jarvis GUI with the 30-query set (typed turns).

Usage: python tests/latency_harness.py <tag> [max_queries] [category]
Writes logs/latency/<tag>_profile.jsonl, <tag>_composition.json, <tag>_setup.json.
Needs network and a Gemini key; never run from pytest.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.chdir(ROOT)

tag = sys.argv[1] if len(sys.argv) > 1 else "run"
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 30
only = sys.argv[3] if len(sys.argv) > 3 else None
out_dir = ROOT / "logs" / "latency"
out_dir.mkdir(parents=True, exist_ok=True)
profile_path = out_dir / f"{tag}_profile.jsonl"
profile_path.unlink(missing_ok=True)
os.environ["JARVIS_SPEED_PROFILE"] = str(profile_path)

import main  # noqa: E402
from runtime.latency_profile import CURRENT_QUERY  # noqa: E402
from latency_queries import QUERIES  # noqa: E402

LOG = ROOT / "logs" / "jarvis.log"
holder: dict = {}
orig_init = main.JarvisUI.__init__


def _patched_init(self, *a, **k):
    orig_init(self, *a, **k)
    holder["ui"] = self


main.JarvisUI.__init__ = _patched_init
orig_build = main.JarvisLive._build_config if hasattr(main, "JarvisLive") else None


def _dump_composition(cfg) -> None:
    system = str(getattr(cfg, "system_instruction", "") or "")
    tools = []
    for tool in getattr(cfg, "tools", None) or []:
        for decl in getattr(tool, "function_declarations", None) or []:
            blob = json.dumps(decl.model_dump(exclude_none=True), ensure_ascii=False)
            desc = decl.description or ""
            tools.append({"name": decl.name, "chars": len(blob), "desc_chars": len(desc)})
    tools.sort(key=lambda t: -t["chars"])
    sections = [
        {"title": part.strip().splitlines()[0][:80], "chars": len(part)}
        for part in re.split(r"\n(?=#{1,3} |[A-Z][A-Z _&/-]{6,}:?\n)", system)
        if part.strip()
    ]
    (out_dir / f"{tag}_composition.json").write_text(
        json.dumps(
            {
                "system_chars": len(system),
                "tool_count": len(tools),
                "tool_chars": sum(t["chars"] for t in tools),
                "sections": sections,
                "tools": tools,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


def _wrap_build(obj, name):
    fn = getattr(obj, name)

    def wrapper(*a, **k):
        cfg = fn(*a, **k)
        try:
            _dump_composition(cfg)
        except Exception as exc:  # noqa: BLE001
            print("composition dump failed", exc, flush=True)
        return cfg

    setattr(obj, name, wrapper)


for owner in (main, getattr(main, "JarvisLive", None)):
    if owner is not None and hasattr(owner, "_build_config"):
        _wrap_build(owner, "_build_config")
        break


def _count() -> int:
    try:
        return sum(1 for _ in profile_path.open(encoding="utf-8"))
    except OSError:
        return 0


def _setup_seconds() -> dict:
    text = LOG.read_text(encoding="utf-8", errors="ignore").splitlines()
    stamp = re.compile(r"^\[(\d+):(\d+):(\d+\.\d+)\]")

    def secs(line: str) -> float:
        h, m, s = stamp.match(line).groups()
        return int(h) * 3600 + int(m) * 60 + float(s)

    connecting = connected = None
    for line in text[::-1]:
        if connected is None and "[core.live] Connected." in line:
            connected = line
        elif connected is not None and "[core.live] Connecting..." in line:
            connecting = line
            break
    if connecting and connected:
        return {"t_setup_s": round(secs(connected) - secs(connecting), 2)}
    return {"t_setup_s": None}


def driver() -> None:
    while True:
        ui = holder.get("ui")
        jarvis = getattr(ui, "_jarvis", None) if ui else None
        if jarvis is not None and getattr(jarvis, "session", None) is not None:
            break
        time.sleep(1)
    (out_dir / f"{tag}_setup.json").write_text(json.dumps(_setup_seconds()), encoding="utf-8")
    time.sleep(6)
    queries = [q for q in QUERIES if only in (None, q[1])][:limit]
    (out_dir / f"{tag}_queries.json").write_text(
        json.dumps([q[0] for q in queries], ensure_ascii=False), encoding="utf-8"
    )
    for text, *_ in queries:
        before = _count()
        CURRENT_QUERY[0] = text
        print("SEND", text, flush=True)
        threading.Thread(target=jarvis._on_text_command, args=(text,), daemon=True).start()
        t0 = time.time()
        while _count() == before and time.time() - t0 < 120:
            time.sleep(0.5)
        # Let tool follow-up turns settle so they are not charged to the next query.
        quiet_since, seen = time.time(), _count()
        while time.time() - quiet_since < 8 and time.time() - t0 < 150:
            time.sleep(0.5)
            if _count() != seen:
                seen, quiet_since = _count(), time.time()
        print("DONE", round(time.time() - t0, 1), flush=True)
    os._exit(0)


threading.Thread(target=driver, daemon=True).start()
main.main([])
