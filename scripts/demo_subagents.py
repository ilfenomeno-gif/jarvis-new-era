"""End-to-end demo: supervisor -> researcher -> implementer -> report under workspace/demo/.

Usage:
    python scripts/demo_subagents.py            # scripted offline provider (no keys, no network)
    python scripts/demo_subagents.py --real     # DeepSeek + Tavily (needs DEEPSEEK_API_KEY, TAVILY_API_KEY)

The scripted mode exercises the real supervisor, sandbox, plan, checkpoints and report;
only the model replies and the web results are canned, and the output says so.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from plugins import subagents  # noqa: E402

GOAL = "crea un progetto X (CLI todo in Python) con ricerca web"


class ScriptedProvider:
    """Canned replies: tool call first, then a final answer, per role."""

    def __init__(self) -> None:
        self.turns: dict[str, int] = {}

    def chat(self, messages, max_tokens=2048):
        role = messages[0]["content"].split("# Role: ", 1)[1].split()[0]
        n = self.turns[role] = self.turns.get(role, 0) + 1
        if role == "researcher":
            if n == 1:
                return json.dumps({"tool": "web_research.search", "args": {"query": "python argparse todo cli"}})
            return ("## Findings\n- argparse is the standard-library CLI parser "
                    "[argparse docs](https://docs.python.org/3/library/argparse.html)\n"
                    "## Sources\n- https://docs.python.org/3/library/argparse.html\n"
                    "## Assumptions\n- demo mode: web results are canned\n")
        if role == "implementer":
            if n == 1:
                return json.dumps({"tool": "fs_sandbox.write_file", "args": {
                    "path": "x/todo.py",
                    "content": '"""Tiny todo CLI. argparse is used because it is in the stdlib (no dependency)."""\n'
                               "import argparse\n\n\ndef main() -> None:\n"
                               "    p = argparse.ArgumentParser(description='todo')\n"
                               "    p.add_argument('item')\n    print('added:', p.parse_args().item)\n\n\n"
                               "if __name__ == '__main__':\n    main()\n"}})
            return "## Files\n- x/todo.py\n## Notes\n- done\n## Assumptions\n- Python 3.10+\n"
        return "done"


class CannedWeb:
    @staticmethod
    def search(query, max_results=5, topic="general"):
        return {"ok": True, "results": [{"title": "argparse docs", "url": "https://docs.python.org/3/library/argparse.html"}]}

    @staticmethod
    def fetch(url, max_chars=8000):
        return {"ok": False, "error": "demo"}


def main() -> int:
    real = "--real" in sys.argv
    kwargs = {} if real else {"provider_factory": lambda n, c, model=None: SCRIPTED, "web": CannedWeb}
    sup = subagents.Supervisor(**kwargs)
    steps = [
        {"role": "researcher", "task": "Find how to build a CLI with the standard library; cite sources."},
        {"role": "implementer", "task": "Create the project files under x/ (todo.py)."},
    ]
    out = sup.start(GOAL, "demo", steps=steps)
    print("mode:", "real providers" if real else "SCRIPTED (canned model replies)")
    print(json.dumps(out, indent=2))
    return 0 if out["ok"] else 1


SCRIPTED = ScriptedProvider()

if __name__ == "__main__":
    raise SystemExit(main())
